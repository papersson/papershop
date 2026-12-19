"""Tests for frontier visual craft, anti-slop enforcement, Emil motion curves, 60 fps, grayscale sheets, and CC0 contact sounds."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from film import cast, checked, figure, lint, sound, story, words
from film.pictures import figure as pic_figure, frames, stage
from film.sync import values as sync_values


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


def test_matte_look_palette_and_zero_hue_drift() -> None:
    p1 = story.Plan("MVCC snapshot visibility", "r", "x", "matte | calm, precise", {}, {}, ())
    p2 = story.Plan("B-tree split cascade", "r", "x", "matte | calm, precise", {}, {}, ())
    l1, l2 = cast.look(p1), cast.look(p2)
    assert l1.manner == "matte"
    assert l1.colours == l2.colours  # zero vary() hue drift across distinct titles
    assert l1.colours["paper"] == "#0B0B0D"
    assert l1.colours["surface"] == "#131316"
    assert l1.colours["surface2"] == "#19191D"
    assert l1.colours["surface3"] == "#222228"
    assert l1.colours["ring"] == "#28282A"
    assert l1.colours["ink"] == "#EDEDEF"
    assert l1.colours["muted"] == "#8A8F98"
    assert l1.colours["accent"] == "#5E9EFF"
    assert l1.colours["positive"] == "#4CC38A"
    assert l1.colours["caution"] == "#D9A45B"
    assert l1.colours["warn"] == "#E56B6F"
    # Solid low-luminance semantic tints sit quietly above ground and well below full accent luminance.
    for tint, base in (
        ("accent_fill", "accent"),
        ("positive_fill", "positive"),
        ("caution_fill", "caution"),
        ("warn_fill", "warn"),
    ):
        assert tint in l1.colours
        assert stage._luma(l1.colours["paper"]) < stage._luma(l1.colours[tint]) < stage._luma(l1.colours[base])
        assert cast._contrast(l1.colours[base], l1.colours["paper"]) >= 4.5


def test_tiered_figure_typography_floor() -> None:
    night = _night_look()
    # On night (48 px floor): muted and data-role="meta" at 28 px pass, primary stays >= 48 px.
    tiered = _svg(
        '<g id="card">'
        '<rect x="120" y="140" width="760" height="320" rx="14" fill="surface" stroke="ring" stroke-width="1"/>'
        '<text x="160" y="210" font-family="Geist Mono" font-size="28" fill="muted">ACCOUNT 2</text>'
        '<text x="160" y="290" font-family="Geist" font-size="56" fill="ink">$500</text>'
        '<text x="160" y="360" font-family="Geist" font-size="28" fill="caution" data-role="meta">commits after snapshot</text>'
        '</g>'
    )
    fig = figure.parse("board", "ledger", tiered, night, text_min=stage.FLOOR)
    assert "card" in fig.parts

    # Primary text under 48 px is refused on night.
    small_primary = _svg(
        '<g id="card">'
        '<rect x="120" y="140" width="760" height="220" rx="14" fill="surface" stroke="ring" stroke-width="1"/>'
        '<text x="160" y="260" font-family="Geist" font-size="36" fill="ink">Too small</text>'
        '</g>'
    )
    with pytest.raises(story.Refusal) as err_primary:
        figure.parse("board", "ledger", small_primary, night, text_min=stage.FLOOR)
    assert any("at least 48 px" in item.reason for item in err_primary.value.items)

    # Secondary text below 28 px is refused on night.
    tiny_meta = _svg(
        '<g id="card">'
        '<rect x="120" y="140" width="760" height="220" rx="14" fill="surface" stroke="ring" stroke-width="1"/>'
        '<text x="160" y="260" font-family="Geist" font-size="24" fill="muted">Too tiny</text>'
        '</g>'
    )
    with pytest.raises(story.Refusal) as err_meta:
        figure.parse("board", "ledger", tiny_meta, night, text_min=stage.FLOOR)
    assert any("at least 28 px" in item.reason for item in err_meta.value.items)

    # On matte: precision UI scale allows 20 px metadata and 26 px row labels alongside >= 44 px hero values.
    look = cast.look(story.Plan("MVCC", "r", "x", "matte | calm", {}, {}, ()))
    matte_ui = _svg(
        '<g id="card">'
        '<rect x="120" y="140" width="760" height="320" rx="14" fill="surface" stroke="ring" stroke-width="1"/>'
        '<text x="160" y="200" font-family="Geist Mono" font-size="22" fill="muted">bank.accounts</text>'
        '<text x="160" y="260" font-family="Geist" font-size="30" fill="ink">Account 1</text>'
        '<text x="160" y="340" font-family="Geist Mono" font-size="52" fill="ink">$500</text>'
        '</g>'
    )
    fig_m = figure.parse("board", "ledger", matte_ui, look, text_min=stage.FLOOR)
    assert "card" in fig_m.parts

    # Matte still refuses primary text below 26 px and metadata below 20 px.
    matte_too_small_lbl = _svg(
        '<g id="card">'
        '<rect x="120" y="140" width="760" height="220" rx="14" fill="surface" stroke="ring" stroke-width="1"/>'
        '<text x="160" y="260" font-family="Geist" font-size="22" fill="ink">Sub-26 primary</text>'
        '</g>'
    )
    with pytest.raises(story.Refusal) as err_m_lbl:
        figure.parse("board", "ledger", matte_too_small_lbl, look, text_min=stage.FLOOR)
    assert any("at least 26 px" in item.reason for item in err_m_lbl.value.items)

    matte_too_small_meta = _svg(
        '<g id="card">'
        '<rect x="120" y="140" width="760" height="220" rx="14" fill="surface" stroke="ring" stroke-width="1"/>'
        '<text x="160" y="260" font-family="Geist" font-size="16" fill="muted">Sub-20 meta</text>'
        '</g>'
    )
    with pytest.raises(story.Refusal) as err_m_meta:
        figure.parse("board", "ledger", matte_too_small_meta, look, text_min=stage.FLOOR)
    assert any("at least 20 px" in item.reason for item in err_m_meta.value.items)

    # Unknown data-role value is refused.
    bad_role = _svg(
        '<g id="card">'
        '<text x="160" y="260" font-family="Geist" font-size="48" fill="ink" data-role="caption">Bad role</text>'
        '</g>'
    )
    with pytest.raises(story.Refusal) as err_role:
        figure.parse("board", "ledger", bad_role, look, text_min=stage.FLOOR)
    assert any("data-role" in item.reason for item in err_role.value.items)

    # Dashed hidden-state container borders pass figure_craft while solid saturated strokes still flag.
    dashed = _svg(
        '<g id="card">'
        '<rect x="120" y="140" width="600" height="240" rx="14" fill="caution_fill" stroke="caution" stroke-width="2" stroke-dasharray="8 6"/>'
        '<text x="160" y="270" font-family="Geist" font-size="48" fill="ink">Hidden write</text>'
        '</g>'
    )
    assert not any("uses saturated stroke=" in f["says"] for f in lint.figure_craft([_seen_for(dashed, look)]))

    solid = _svg(
        '<g id="card">'
        '<rect x="120" y="140" width="600" height="240" rx="14" fill="caution_fill" stroke="caution" stroke-width="2"/>'
        '<text x="160" y="270" font-family="Geist" font-size="48" fill="ink">Hidden write</text>'
        '</g>'
    )
    assert any("uses saturated stroke=" in f["says"] for f in lint.figure_craft([_seen_for(solid, look)]))


def test_figure_deep_quiet_unclamped_at_48px_and_matte() -> None:
    import re
    from film.direction import Dim, LightInDiagram

    look = cast.look(story.Plan("MVCC", "r", "x", "matte | calm", {}, {}, ()))
    svg_text = _svg(
        '<g id="lit_box">'
        '<rect x="120" y="140" width="520" height="220" rx="12" fill="surface2" stroke="ring" stroke-width="1"/>'
        '<text x="160" y="265" font-family="Geist" font-size="48" fill="ink">Tx 12</text>'
        '</g>'
        '<g id="bg_box">'
        '<rect x="760" y="140" width="520" height="220" rx="12" fill="surface2" stroke="ring" stroke-width="1"/>'
        '<text x="800" y="265" font-family="Geist" font-size="48" fill="ink">Tx 11</text>'
        '</g>'
    )
    fig = figure.parse("board", "ledger", svg_text, look, text_min=stage.FLOOR)
    plan = story.Plan(
        "MVCC", "r", "x", "matte | calm", {}, {},
        (story.Head(1, "Focus tx 12", (), "blank", "ledger"),),
        figures={"board": fig},
    )
    sent = story.Sentence(
        "Transaction twelve reads account two while eleven waits.",
        ("Transaction", "twelve", "reads", "account", "two", "while", "eleven", "waits"),
        (),
        (LightInDiagram("board", ("lit_box",), cue=0),),
        0,
    )
    ch = story.Chapter(1, ("Focus",), (sent,), figures=("board",))
    sp = [words.Spoken(np.zeros(words.RATE, np.float32), tuple(i * 0.12 for i in range(8)), tuple(i * 0.12 + 0.1 for i in range(8)))]
    tl_modern = stage.stage(ch, plan, {}, sp, look, text_min=stage.FLOOR, allow_shortfall=True)
    # Sample during sentence 0 after FOCUS (0.35s) settles: sentence starts at LEAD_IN (0.6s), so t=1.1s is mid-sentence.
    svg_modern = stage.frame(tl_modern, {}, round(1.1 * stage.FPS))
    lit_m = re.search(r'<g id="board-lit_box"([^>]*)>', svg_modern)
    bg_m = re.search(r'<g id="board-bg_box"[^>]*opacity="([0-9.]+)"', svg_modern)
    assert lit_m is not None and "opacity=" not in lit_m.group(1)
    assert bg_m is not None and float(bg_m.group(1)) == pytest.approx(pic_figure.FIGURE_QUIET, abs=0.01)

    # Explicit .quiet also reaches FIGURE_QUIET = 0.18 on 48 px / matte figures.
    sent_q = story.Sentence(
        "Transaction twelve reads account two while eleven waits.",
        ("Transaction", "twelve", "reads", "account", "two", "while", "eleven", "waits"),
        (),
        (Dim("board", ("bg_box",), cue=0),),
        0,
    )
    ch_q = story.Chapter(1, ("Quiet",), (sent_q,), figures=("board",))
    tl_q = stage.stage(ch_q, plan, {}, sp, look, text_min=stage.FLOOR, allow_shortfall=True)
    svg_q = stage.frame(tl_q, {}, round(1.1 * stage.FPS))
    bg_q = re.search(r'<g id="board-bg_box"[^>]*opacity="([0-9.]+)"', svg_q)
    assert bg_q is not None and float(bg_q.group(1)) == pytest.approx(pic_figure.FIGURE_QUIET, abs=0.01)

    # Legacy 34 px night look keeps contrast-clamped quiet dimming (>= 0.50).
    night_lk = _night_look()
    fig_leg = figure.parse("board", "ledger", svg_text, night_lk, text_min=stage.TEXT_MIN)
    plan_leg = story.Plan(
        "MVCC", "r", "x", "night | plain", {}, {},
        (story.Head(1, "Focus tx 12", (), "blank", "ledger"),),
        figures={"board": fig_leg},
    )
    tl_leg = stage.stage(ch, plan_leg, {}, sp, night_lk, text_min=stage.TEXT_MIN, allow_shortfall=True)
    svg_leg = stage.frame(tl_leg, {}, round(1.1 * stage.FPS))
    bg_leg = re.search(r'<g id="board-bg_box"[^>]*opacity="([0-9.]+)"', svg_leg)
    assert bg_leg is not None and float(bg_leg.group(1)) >= 0.50


def test_declarative_data_sound_cues_flow_to_timeline_and_render(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    from film import make

    look = cast.look(story.Plan("MVCC", "r", "x", "matte | calm", {}, {}, ()))
    svg_text = _svg(
        '<g id="wall" data-hidden="1" data-sound="click">'
        '<line x1="600" y1="120" x2="600" y2="960" stroke="accent" stroke-width="3" stroke-dasharray="10 8"/>'
        '</g>'
        '<g id="card" data-hidden="1" data-sound="enter">'
        '<rect x="700" y="240" width="520" height="220" rx="14" fill="surface2" stroke="ring" stroke-width="1"/>'
        '<text x="760" y="365" font-family="Geist" font-size="48" fill="ink">$500</text>'
        '</g>'
    )
    fig = figure.parse("board", "ledger", svg_text, look, text_min=stage.FLOOR)
    assert fig.sounds == {"wall": "click", "card": "enter"}

    # Invalid data-sound value and missing id are refused.
    with pytest.raises(story.Refusal) as bad_val:
        figure.parse("board", "ledger", _svg('<rect id="x" x="100" y="100" width="200" height="200" fill="surface" data-sound="whoosh"/>'), look, text_min=stage.FLOOR)
    assert any("data-sound" in item.reason for item in bad_val.value.items)
    with pytest.raises(story.Refusal) as no_id:
        figure.parse("board", "ledger", _svg('<rect x="100" y="100" width="200" height="200" fill="surface" data-sound="click"/>'), look, text_min=stage.FLOOR)
    assert any("with an id" in item.reason for item in no_id.value.items)

    # Full render writes sfx.wav and emits click + enter events in film.json.
    def fake_speak(text: str, *_args: object, **_kwargs: object) -> words.Spoken:
        ws = text.split()
        n = max(1, len(ws))
        starts = tuple(round(i * 0.2, 3) for i in range(n))
        ends = tuple(round(i * 0.2 + 0.18, 3) for i in range(n))
        return words.Spoken(np.zeros(int(round(n * 0.2 * words.RATE)), np.float32), starts, ends)

    monkeypatch.setattr(words, "speak", fake_speak)
    root = tmp_path / "sound_film"
    (root / "cast").mkdir(parents=True)
    (root / "floor.txt").write_text("48\n", encoding="utf-8")
    (root / "cast" / "board.svg").write_text(svg_text, encoding="utf-8")
    (root / "cast" / "ledger.svg").write_text(svg_text, encoding="utf-8")
    (root / "plan.txt").write_text(
        "T Snapshot click\n"
        "R One wall and one value.\n"
        "X Account 2 holds $500.\n"
        "L matte | calm\n"
        "F board | account ledger\n"
        "F ledger | second ledger view\n"
        "H 1 Show the wall and balance | | opens: blank | closes: ledger\n",
        encoding="utf-8",
    )
    (root / "ch1.txt").write_text(
        "B Snapshot wall | F board\n"
        "S The snapshot wall drops and the five hundred dollar balance appears.\n"
        "> board.show wall @wall\n"
        "> board.show card @balance\n"
        "\n"
        "B Check balance | F board\n"
        "S The reader inspects the five hundred dollar row.\n"
        "> board.look card @row\n"
        "\n"
        "B Second ledger | F ledger\n"
        "S The ledger keeps the five hundred dollar balance intact.\n"
        "> ledger.show card @balance\n",
        encoding="utf-8",
    )
    asyncio.run(make.render(root))
    manifest = json.loads((root / "film.json").read_text(encoding="utf-8"))
    kinds = {ev["kind"] for ev in manifest["sounds"]}
    assert kinds == {"click", "enter"}
    assert (root / "sfx.wav").is_file() and (root / "sfx.wav").stat().st_size > 44


def test_matte_hairline_and_hierarchy_lint() -> None:
    matte = cast.look(story.Plan("MVCC", "r", "x", "matte | calm", {}, {}, ()))
    chunky = _svg(
        '<g id="card">'
        '<rect x="120" y="140" width="760" height="320" rx="14" fill="surface" stroke="ring" stroke-width="1"/>'
        '<line x1="160" y1="220" x2="820" y2="220" stroke="accent" stroke-width="5"/>'
        '<circle cx="180" cy="300" r="10" fill="positive"/>'
        '<text x="210" y="310" font-family="Geist" font-size="28" fill="ink">Flat label one</text>'
        '<text x="210" y="380" font-family="Geist" font-size="30" fill="ink">Flat label two</text>'
        '</g>'
    )
    msgs = [f["says"] for f in lint.figure_craft([_seen_for(chunky, matte)])]
    assert any("chunky stroke-width" in m for m in msgs)
    assert any("oversized status dot" in m for m in msgs)
    assert any("lack hero hierarchy" in m for m in msgs)

    crisp = _svg(
        '<g id="card">'
        '<rect x="120" y="140" width="760" height="320" rx="14" fill="surface" stroke="ring" stroke-width="1"/>'
        '<line x1="160" y1="220" x2="820" y2="220" stroke="accent" stroke-width="1.5"/>'
        '<circle cx="180" cy="300" r="4.5" fill="positive"/>'
        '<text x="210" y="295" font-family="Geist Mono" font-size="22" fill="muted">bank.accounts</text>'
        '<text x="210" y="370" font-family="Geist Mono" font-size="52" fill="ink">$500</text>'
        '</g>'
    )
    assert lint.figure_craft([_seen_for(crisp, matte)]) == []


def test_procedural_scene_sandbox_rejects_unsafe_code_and_bad_svg() -> None:
    from film import scene as scene_mod

    with pytest.raises(story.Refusal) as bad_imp:
        scene_mod.parse("bad", "bad", "import os\ndef render_svg(t, cues): return ''\n")
    assert any("import 'os' is not allowed" in item.reason for item in bad_imp.value.items)

    with pytest.raises(story.Refusal) as bad_call:
        scene_mod.parse("bad", "bad", "def render_svg(t, cues):\n  open('/etc/passwd')\n  return ''\n")
    assert any("'open' is not allowed" in item.reason for item in bad_call.value.items)

    with pytest.raises(story.Refusal) as bad_dunder:
        scene_mod.parse("bad", "bad", "def render_svg(t, cues):\n  return str(().__class__)\n")
    assert any("dunder attribute" in item.reason for item in bad_dunder.value.items)

    with pytest.raises(story.Refusal) as bad_svg:
        scene_mod.parse(
            "bad",
            "bad",
            "from film import ui\ndef render_svg(t, cues):\n"
            "  return ui.svg_doc('<defs><linearGradient id=\"g\"/></defs>')\n",
        )
    assert any("<linearGradient> is disallowed" in item.reason for item in bad_svg.value.items)


def test_procedural_scene_renders_cues_and_contact_sounds(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    from film import make, ui

    def fake_speak(text: str, *_args: object, **_kwargs: object) -> words.Spoken:
        ws = text.split()
        n = max(1, len(ws))
        starts = tuple(round(i * 0.22, 3) for i in range(n))
        ends = tuple(round(i * 0.22 + 0.19, 3) for i in range(n))
        return words.Spoken(np.zeros(int(round(n * 0.22 * words.RATE)), np.float32), starts, ends)

    monkeypatch.setattr(words, "speak", fake_speak)

    scene_py = '''\
from film import ui

CUES = ("sql_start", "wall_drop", "row_ready")

def contact_sounds(cues):
    t0 = cues["sql_start"]
    return {
        "keys": [t0 + i * 0.05 for i in range(4)],
        "enters": [t0 + 0.25],
        "clicks": [cues["wall_drop"]],
    }

def render_svg(t, cues, look):
    pal = ui.palette_for(look)
    p_box = ui.prog(t, cues["sql_start"], 0.35, ui.EASE_OUT_EXPO)
    p_wall = ui.prog(t, cues["wall_drop"], 0.30, ui.EASE_OUT_EXPO)
    p_row = ui.prog(t, cues["row_ready"], 0.35, ui.EASE_IN_OUT_CUBIC)
    parts = []
    if p_box > 0.01:
        sc = ui.lerp(0.965, 1.0, p_box)
        tr = ui.scale_around(960, 420, sc)
        parts.append(f'<g opacity="{p_box:.3f}"{tr}>')
        parts.append(ui.surface_box(460, 220, 1000, 400, rx=14, fill=pal.surface_1, ring=pal.ring_default))
        parts.append(ui.text_el(496, 274, "bank.accounts", 22, pal.ink_tertiary, mono=True))
        parts.append(ui.text_el(496, 354, "Account 2", 32, pal.ink_primary, weight=500))
        parts.append(ui.text_el(1424, 360, "$500", 52, pal.ink_primary, weight=600, mono=True, anchor="end"))
        parts.append("</g>")
    if p_wall > 0.01:
        parts.append(ui.axis_wall(960, 140, 940, pal.accent, p_wall))
    if p_row > 0.01:
        parts.append(ui.status_dot(996, 520, pal.positive, r=4.5))
        parts.append(ui.text_el(1014, 528, "Visible", 26, pal.positive, weight=500, opacity=p_row))
    return ui.svg_doc("\\n".join(parts), ground=pal.ground)
'''
    root = tmp_path / "proc_film"
    (root / "cast").mkdir(parents=True)
    (root / "floor.txt").write_text("48\n", encoding="utf-8")
    (root / "cast" / "mvcc.py").write_text(scene_py, encoding="utf-8")
    (root / "plan.txt").write_text(
        "T Snapshot visibility\n"
        "R A reader sees versions committed before its snapshot.\n"
        "X Account 2 holds $500 across the snapshot wall.\n"
        "L matte | calm, precise\n"
        "F mvcc | procedural MVCC ledger and timeline\n"
        "H 1 Show the snapshot wall and visible balance | | opens: ledger | closes: wall\n",
        encoding="utf-8",
    )
    (root / "ch1.txt").write_text(
        "B Ledger | F mvcc\n"
        "S Account 2 holds 500 dollars when the reader queries it.\n"
        "> mvcc.cue sql_start @queries\n"
        "\n"
        "B Wall | F mvcc\n"
        "S The snapshot wall drops cleanly.\n"
        "> mvcc.cue wall_drop @wall\n"
        "\n"
        "B Visible | F mvcc\n"
        "S Five hundred dollars remains visible to the reader.\n"
        "> mvcc.cue row_ready @visible\n",
        encoding="utf-8",
    )

    # Confirm ui.palette_for resolves matte palette cleanly.
    pal = ui.palette_for(cast.look(story.Plan("MVCC", "r", "1", "matte | calm", {}, {}, ())))
    assert pal.ground == "#0B0B0D" and pal.caution == "#D9A45B"

    # Render at 60 fps + grayscale sheet + lint check.
    asyncio.run(make.render(root, fps=60))
    make.sheet(root, root / "sheet.png", grayscale=True)
    assert (root / "film.mp4").is_file()
    assert (root / "sheet-1.png").is_file()
    assert (root / "sheet-gray-1.png").is_file()
    assert (root / "sfx.wav").is_file() and (root / "sfx.wav").stat().st_size > 44
    manifest = json.loads((root / "film.json").read_text(encoding="utf-8"))
    kinds = {ev["kind"] for ev in manifest["sounds"]}
    assert kinds == {"key", "enter", "click"}

    probe = subprocess.check_output(
        [
            frames.tool_path("ffprobe"),
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=r_frame_rate",
            "-of", "csv=p=0",
            str(root / "film.mp4"),
        ],
        text=True,
    ).strip()
    assert "60/1" in probe

    # figure_craft, checked.still, and sync.unshown_value all read the rendered procedural scene cleanly.
    plan, chapters, _ = make.from_disk(make.folder_of(root), text_min=stage.FLOOR)
    ch1 = chapters[1][0]
    lk = cast.look(plan)
    sp = [fake_speak(s.text) for s in ch1.sentences]
    tl = stage.stage(ch1, plan, {}, sp, lk, text_min=stage.FLOOR, allow_shortfall=True)
    seen = lint.Seen(plan, ch1, tl, {}, 0.0, sp, words.LOCAL, text_min=stage.FLOOR)
    assert lint.figure_craft([seen]) == []
    assert checked.still([seen]) == []
    assert sync_values.unshown_value([seen]) == []


def test_ui_vector_glyphs_clip_wipe_knockout_and_rolling_number() -> None:
    from film import ui

    chk = ui.check_mark(100, 200, ui.POSITIVE, size=14.0)
    crs = ui.cross_mark(120, 200, ui.WARN, size=12.0)
    assert "<path " in chk and "✓" not in chk
    assert "<path " in crs and "✗" not in crs

    ko = ui.label_knockout(200, 300, 120, 28, ground=ui.GROUND)
    assert '<rect ' in ko and f'fill="{ui.GROUND}"' in ko

    for direction in ("ltr", "rtl", "ttb", "btt"):
        wiped = ui.wipe_group("vac_clip", "<rect x='0' y='0' width='100' height='40'/>", 10, 20, 400, 80, p=0.5, direction=direction)
        assert '<clipPath id="vac_clip">' in wiped
        assert 'clip-path="url(#vac_clip)"' in wiped
    assert ui.wipe_group("vac_clip", "<rect/>", 0, 0, 100, 40, p=0.0) == ""

    assert ui.rolling_number(400, 500, 0.5, prefix="$") == "$450"
    assert ui.rolling_number(900, 1000, 1.0, prefix="$") == "$1,000"
    assert ui.rolling_number(0, 100, 0.25, suffix="%", decimals=1, commas=False) == "25.0%"


def test_expanded_rms_calibrated_contact_palette(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    import hashlib
    from film import make, scene

    prov = json.loads((sound.CONTACT_DIR / "provenance.json").read_text(encoding="utf-8"))
    by_kind = {item["kind"]: item for item in prov["sounds"]}
    assert set(by_kind) == set(sound.CONTACT_KINDS)
    for kind, wav_path in sound.CONTACT_FILES.items():
        assert wav_path.is_file()
        assert by_kind[kind]["license"] == "CC0-1.0"
        assert hashlib.sha256(wav_path.read_bytes()).hexdigest() == by_kind[kind]["sha256"]
        _, hp, lp, dip, rms_db = sound.CONTACT_SPECS[kind]
        clip, _ = sound.load_contact(wav_path, rms_db=rms_db, hp_hz=hp, lp_hz=lp, voice_dip_db=dip)
        measured_db = 20.0 * np.log10(max(sound.active_window_rms(clip, sound.RATE), 1e-12))
        assert abs(measured_db - rms_db) < 1.5

    # Active speech lifts contact cue relative to silent pause (perceptually even room).
    look = _night_look()
    t_arr = np.arange(sound.RATE * 2, dtype=np.float32) / sound.RATE
    speech_sig = (0.15 * np.sin(2.0 * np.pi * 220.0 * t_arr[: sound.RATE])).astype(np.float32)
    spoken_speech = [words.Spoken(speech_sig, (0.0,), (1.0,))]
    spoken_silent = [words.Spoken(np.zeros(sound.RATE, np.float32), (0.0,), (1.0,))]
    tl_c = stage.Timeline(2.0, ((0.0, 1.0),), (), look, (), contacts=(("lock", 0.5), ("sweep", 1.5)))
    _, fx_with_speech = sound.track(tl_c, spoken_speech)
    _, fx_in_silence = sound.track(tl_c, spoken_silent)
    speech_rms = float(np.sqrt(np.mean(fx_with_speech[int(0.45 * sound.RATE): int(0.65 * sound.RATE)] ** 2)))
    silent_rms = float(np.sqrt(np.mean(fx_in_silence[int(0.45 * sound.RATE): int(0.65 * sound.RATE)] ** 2)))
    assert speech_rms > silent_rms * 1.4

    # Procedural scene returning slide/lock/stamp/sever/sweep flows cleanly through render -> film.json + sfx.wav.
    def fake_speak(text: str, *_args: object, **_kwargs: object) -> words.Spoken:
        ws = story.split_words(text)
        starts = tuple(round(0.25 * i, 3) for i in range(len(ws)))
        ends = tuple(round(0.25 * i + 0.2, 3) for i in range(len(ws)))
        dur = max(1.2, (ends[-1] + 0.15) if ends else 1.2)
        return words.Spoken(np.zeros(int(round(dur * words.RATE)), np.float32), starts, ends)

    monkeypatch.setattr(words, "speak", fake_speak)
    scene_py = '''
from film import ui

CUES = ("crash", "lock", "sweep")

def contact_sounds(cues):
    return {
        "slides": [cues["s1_start"]],
        "severs": [cues["crash"]],
        "locks": [cues["lock"]],
        "stamps": [cues["lock"] + 0.2],
        "sweeps": [cues["sweep"]],
    }

def render_svg(t, cues, look):
    pal = ui.palette_for(look)
    p = ui.prog(t, cues["s1_start"], 0.3, ui.EASE_OUT_EXPO)
    body = "\\n".join([
        ui.surface_box(360, 240, 1200, 520, rx=14, fill=pal.surface_1, ring=pal.ring_default),
        ui.text_el(420, 340, "Account 2", 34, pal.ink_primary),
        ui.text_el(420, 460, ui.rolling_number(500, 400, p, prefix="$"), 54, pal.ink_primary, mono=True),
        ui.check_mark(640, 444, pal.positive, size=18.0),
    ])
    return ui.svg_doc(body, ground=pal.ground)
'''
    sc = scene.parse("mvcc", "MVCC ledger", scene_py)
    _, _, _, contacts = scene.sounds(sc, {"s1_start": 0.2, "crash": 0.5, "lock": 0.8, "sweep": 1.1}, look)
    assert [k for k, _ in contacts] == ["slide", "sever", "lock", "stamp", "sweep"]

    root = tmp_path / "contact_film"
    (root / "cast").mkdir(parents=True)
    (root / "floor.txt").write_text("48\n", encoding="utf-8")
    (root / "cast" / "mvcc.py").write_text(scene_py, encoding="utf-8")
    (root / "plan.txt").write_text(
        "T Contact cues\n"
        "R Damped studio contacts track real physical state changes.\n"
        "X Account 2 moves from 500 to 400.\n"
        "L matte | calm\n"
        "F mvcc | procedural ledger\n"
        "H 1 Show damped studio contacts | | opens: ledger | closes: wall\n",
        encoding="utf-8",
    )
    (root / "ch1.txt").write_text(
        "B Crash | F mvcc\n"
        "S Contact cues start when the transfer crashes mid flight.\n"
        "> mvcc.cue crash @crashes\n"
        "\n"
        "B Lock | F mvcc\n"
        "S Next the snapshot boundary locks in cleanly.\n"
        "> mvcc.cue lock @locks\n"
        "\n"
        "B Sweep | F mvcc\n"
        "S Finally vacuum sweeps obsolete rows away.\n"
        "> mvcc.cue sweep @sweeps\n",
        encoding="utf-8",
    )
    asyncio.run(make.render(root))
    manifest = json.loads((root / "film.json").read_text(encoding="utf-8"))
    assert {ev["kind"] for ev in manifest["sounds"]} == {"slide", "sever", "lock", "stamp", "sweep"}
    assert (root / "sfx.wav").is_file() and (root / "sfx.wav").stat().st_size > 44


def test_procedural_svg_geometry_and_transition_strip_lint(tmp_path: Path) -> None:
    from film import scene

    bad_scene_py = '''
from film import ui

CUES = ("morph",)

def render_svg(t, cues, look):
    pal = ui.palette_for(look)
    parts = [
        ui.text_el(200, 200, "✓ committed", 28, pal.positive, mono=True),
        ui.text_el(1860, 200, "Clipped right edge text", 36, pal.ink_primary),
    ]
    # Sub-second collision only during [morph+0.05, morph+0.25] (caught by 0.10 s transition strip!)
    dt = t - cues["morph"]
    if 0.0 <= dt <= 0.30:
        parts.append(ui.text_el(500, 500, "Old card title", 36, pal.ink_primary))
        parts.append(ui.text_el(510, 504, "New card title", 36, pal.ink_primary))
    return ui.svg_doc("\\n".join(parts), ground=pal.ground)
'''
    look = cast.look(story.Plan("MVCC", "r", "x", "matte | calm", {}, {}, ()))
    sc = scene.parse("mvcc", "bad procedural scene", bad_scene_py, look=look)
    fig = figure.from_scene(sc)
    plan = story.Plan(
        "MVCC", "r", "x", "matte | calm", {}, {},
        (story.Head(1, "Check geometry", (), "blank", "done"),),
        figures={"mvcc": fig},
    )
    ch = story.parse_chapter(
        "B Morph | F mvcc\n"
        "S Watch two cards collide briefly during the transition.\n"
        "> mvcc.cue morph @Watch\n"
        "\n"
        "B After | F mvcc\n"
        "S Then the layout settles cleanly.\n"
        "> mvcc.cue morph @settles\n"
        "\n"
        "B End | F mvcc\n"
        "S That completes the geometry check.\n"
        "> mvcc.cue morph @completes\n",
        plan, 1, "", on_disk=True, text_min=stage.FLOOR,
    )
    sp = [
        words.Spoken(
            None,
            tuple(0.25 * i for i in range(len(story.split_words(s.text)))),
            tuple(0.25 * i + 0.2 for i in range(len(story.split_words(s.text)))),
            _n_samples=int(3.0 * words.RATE),
        )
        for s in ch.sentences
    ]
    tl = stage.stage(ch, plan, {}, sp, look, text_min=stage.FLOOR, allow_shortfall=True)
    seen = lint.Seen(plan, ch, tl, {}, 0.0, sp, words.LOCAL, text_min=stage.FLOOR)
    found = [f["says"] for f in lint.figure_craft([seen])]
    assert any("tofu" in s for s in found), found
    assert any("clips off-canvas" in s for s in found), found
    assert any("overlapping text" in s for s in found), found


def test_lossless_mp4_chapters_and_sidecar_srt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    from film import make

    def fake_speak(text: str, *_args: object, **_kwargs: object) -> words.Spoken:
        ws = story.split_words(text)
        starts = tuple(round(0.25 * i, 3) for i in range(len(ws)))
        ends = tuple(round(0.25 * i + 0.2, 3) for i in range(len(ws)))
        dur = max(1.2, (ends[-1] + 0.15) if ends else 1.2)
        return words.Spoken(np.zeros(int(round(dur * words.RATE)), np.float32), starts, ends)

    monkeypatch.setattr(words, "speak", fake_speak)

    scene_py = '''
from film import ui

CUES = ("show",)

def render_svg(t, cues, look):
    pal = ui.palette_for(look)
    return ui.svg_doc(ui.text_el(200, 300, "Chapter test", 48, pal.ink_primary), ground=pal.ground)
'''
    root = tmp_path / "chaptered_film"
    (root / "cast").mkdir(parents=True)
    (root / "floor.txt").write_text("48\n", encoding="utf-8")
    (root / "cast" / "board.py").write_text(scene_py, encoding="utf-8")
    (root / "plan.txt").write_text(
        "T Chaptered MP4\n"
        "R Chapters embed losslessly while captions stay in a sidecar SRT.\n"
        "X 2 chapters render with 0 subtitle streams.\n"
        "L matte | calm\n"
        "F board | simple board\n"
        "H 1 Opening chapter | | opens: board | closes: board\n"
        "H 2 Closing chapter | | opens: board | closes: board\n",
        encoding="utf-8",
    )
    (root / "ch1.txt").write_text(
        "B First | F board\n"
        "S Opening chaptered video introduces the layout cleanly.\n"
        "> board.cue show @Opening\n"
        "\n"
        "B Middle | F board\n"
        "S The middle beat keeps the view steady.\n"
        "> board.cue show @middle\n"
        "\n"
        "B End | F board\n"
        "S Chapter one wraps up cleanly.\n"
        "> board.cue show @wraps\n",
        encoding="utf-8",
    )
    (root / "ch2.txt").write_text(
        "B Second | F board\n"
        "S Closing chapter finishes the tour cleanly.\n"
        "> board.cue show @Closing\n"
        "\n"
        "B Hold | F board\n"
        "S Captions stay external in the sidecar file.\n"
        "> board.cue show @Captions\n"
        "\n"
        "B Done | F board\n"
        "S Both chapters appear in the final container.\n"
        "> board.cue show @Both\n",
        encoding="utf-8",
    )
    asyncio.run(make.render(root))

    # Sidecar film.srt exists and has valid SRT cues.
    srt = (root / "film.srt").read_text(encoding="utf-8")
    srt_flat = " ".join(srt.split())
    assert "-->" in srt
    assert "Opening chaptered video introduces the layout cleanly." in srt_flat
    assert "Closing chapter finishes the tour cleanly." in srt_flat

    # Default render keeps strictly [video, audio] streams (verifier-safe) while writing sidecar film.srt.
    probe_default = json.loads(
        subprocess.check_output(
            [
                frames.tool_path("ffprobe"),
                "-v", "error",
                "-show_streams",
                "-of", "json",
                str(root / "film.mp4"),
            ],
            text=True,
        )
    )
    assert [s["codec_type"] for s in probe_default["streams"]] == ["video", "audio"]

    # Opt-in --chapters embeds clickable native MP4 chapters losslessly with zero subtitle stream.
    asyncio.run(make.render(root, embed_chapters=True))
    probe = json.loads(
        subprocess.check_output(
            [
                frames.tool_path("ffprobe"),
                "-v", "error",
                "-show_chapters",
                "-show_streams",
                "-of", "json",
                str(root / "film.mp4"),
            ],
            text=True,
        )
    )
    codec_types = [s["codec_type"] for s in probe["streams"]]
    assert "subtitle" not in codec_types
    assert [c for c in codec_types if c != "data"] == ["video", "audio"]
    titles = [c["tags"]["title"] for c in probe["chapters"]]
    assert titles == ["Opening chapter", "Closing chapter"]


def test_insert_breaths_pre_consonant_quiet_valley_and_timing_shift() -> None:
    sr = words.RATE
    t = np.arange(int(2.4 * sr), dtype=np.float32) / sr
    sig = np.zeros_like(t)
    # Word 0: [0.10, 0.55], quiet valley around [0.48, 0.54]
    w0 = (t >= 0.10) & (t < 0.47)
    sig[w0] = 0.35 * np.sin(2.0 * np.pi * 240.0 * t[w0])
    # Word 1 consonant onset starts early at 0.56 (25 ms before nominal start 0.585)
    w1_onset = (t >= 0.56) & (t < 0.585)
    sig[w1_onset] = 0.45 * np.sin(2.0 * np.pi * 1800.0 * t[w1_onset])
    w1 = (t >= 0.585) & (t < 1.10)
    sig[w1] = 0.35 * np.sin(2.0 * np.pi * 300.0 * t[w1])
    # Word 2: [1.30, 1.85]
    w2 = (t >= 1.30) & (t < 1.85)
    sig[w2] = 0.35 * np.sin(2.0 * np.pi * 260.0 * t[w2])

    spoken = words.Spoken(sig, (0.10, 0.585, 1.30), (0.55, 1.15, 1.85), _n_samples=len(sig))
    breathed = words.insert_breaths(spoken, [(0, 0.60), (1, 0.50)])
    assert breathed.samples is not None
    assert len(breathed.samples) == len(sig) + int(round(0.60 * sr)) + int(round(0.50 * sr))
    assert breathed.starts[0] == pytest.approx(0.10, abs=1e-4)
    assert breathed.ends[0] == pytest.approx(0.55, abs=1e-4)
    assert breathed.starts[1] == pytest.approx(0.585 + 0.60, abs=1e-4)
    assert breathed.ends[1] == pytest.approx(1.15 + 0.60, abs=1e-4)
    assert breathed.starts[2] == pytest.approx(1.30 + 1.10, abs=1e-4)
    assert breathed.ends[2] == pytest.approx(1.85 + 1.10, abs=1e-4)

    # Confirm the silence cut landed BEFORE word 1's early 0.56s consonant burst (zero high-freq energy before pause).
    out = breathed.samples
    # Somewhere inside [0.47, 0.55] sits the 0.60s zero-amplitude silence run; check there is a full 0.58s silent run
    # starting strictly before 0.56s (so the early 1800 Hz consonant did NOT leak ahead of the pause!).
    silent_mask = np.abs(out) < 1e-6
    run_len = int(0.58 * sr)
    early_slice = silent_mask[: int(1.20 * sr)]
    csum = np.convolve(early_slice.astype(np.int32), np.ones(run_len, dtype=np.int32), mode="valid")
    first_pause = int(np.argmax(csum >= run_len))
    assert csum[first_pause] >= run_len
    assert first_pause / sr < 0.555

    # Timing-only Spoken (samples=None) shifts starts/ends and _n_samples cleanly.
    est = words.Spoken(None, (0.1, 0.6, 1.2), (0.5, 1.1, 1.7), _n_samples=int(2.0 * sr))
    est_b = words.insert_breaths(est, [(0, 0.65)])
    assert est_b.samples is None
    assert est_b.starts[1] == pytest.approx(1.25, abs=1e-4)
    assert est_b.seconds == pytest.approx(2.65, abs=1e-4)


def test_attention_budget_metrics_and_ambient_drift_lint() -> None:
    from film import scene, ui

    assert pic_figure.FIGURE_QUIET == pytest.approx(0.18)
    assert ui.DIM_GROUND == pytest.approx(0.18)
    assert ui.spotlight(0.0) == pytest.approx(0.18)
    assert ui.spotlight(1.0) == pytest.approx(1.0)

    look = cast.look(story.Plan("MVCC", "r", "x", "matte | calm", {}, {}, ()))

    def _make_seen(scene_src: str) -> lint.Seen:
        sc = scene.parse("mvcc", "attention scene", scene_src, look=look)
        fig = figure.from_scene(sc)
        plan = story.Plan(
            "MVCC", "r", "1", "matte | calm", {}, {},
            (story.Head(1, "Attention test", (), "blank", "done"),),
            figures={"mvcc": fig},
        )
        ch = story.parse_chapter(
            "B First | F mvcc\n"
            "S Transaction twelve starts reading account two cleanly.\n"
            "> mvcc.cue step1 @starts\n"
            "\n"
            "B Second | F mvcc\n"
            "S Next the snapshot boundary holds calm while you read.\n"
            "> mvcc.cue step2 @boundary\n"
            "\n"
            "B Third | F mvcc\n"
            "S Finally check one accepts the committed row.\n"
            "> mvcc.cue step3 @accepts\n",
            plan, 1, "", on_disk=True, text_min=stage.FLOOR,
        )
        sp = [
            words.Spoken(
                None,
                tuple(0.35 * i for i in range(len(story.split_words(s.text)))),
                tuple(0.35 * i + 0.25 for i in range(len(story.split_words(s.text)))),
                _n_samples=int(3.2 * words.RATE),
            )
            for s in ch.sentences
        ]
        tl = stage.stage(ch, plan, {}, sp, look, text_min=stage.FLOOR, allow_shortfall=True)
        return lint.Seen(plan, ch, tl, {}, 0.0, sp, words.LOCAL, text_min=stage.FLOOR)

    bad_scene = '''
from film import ui

CUES = ("step1", "step2", "step3")

def render_svg(t, cues, look):
    pal = ui.palette_for(look)
    px = 200.0 + t * 110.0
    parts = [
        ui.text_el(140, 80, "ACT II", 22, pal.ink_secondary, mono=True),
        ui.text_el(1780, 80, "TIME →", 22, pal.ink_secondary, mono=True, anchor="end"),
        f'<line x1="{ui.fmt(px)}" y1="120" x2="{ui.fmt(px)}" y2="960" stroke="{pal.accent}" stroke-width="1.5"/>',
        ui.surface_box(120 + (t * 8.0), 180, 260, 120, rx=10, fill=pal.surface_1, ring=pal.ring_default),
        ui.surface_box(820 + (t * 8.0), 180, 260, 120, rx=10, fill=pal.surface_1, ring=pal.ring_default),
        ui.surface_box(1420 + (t * 8.0), 180, 260, 120, rx=10, fill=pal.surface_1, ring=pal.ring_default),
        ui.surface_box(120 + (t * 8.0), 680, 260, 120, rx=10, fill=pal.surface_1, ring=pal.ring_default),
        ui.surface_box(1420 + (t * 8.0), 680, 260, 120, rx=10, fill=pal.surface_1, ring=pal.ring_default),
    ]
    prose = " ".join(f"word{i}" for i in range(64))
    parts.append(ui.text_el(140, 980, prose, 22, pal.ink_secondary))
    return ui.svg_doc("\\n".join(parts), ground=pal.ground)
'''
    seen_bad = _make_seen(bad_scene)
    metrics_bad = lint.attention_metrics([seen_bad])
    assert metrics_bad["words_avg"] > lint.ATTENTION_WORDS_AVG_MAX
    assert metrics_bad["moving_pct"] > lint.ATTENTION_MOVING_PCT_MAX
    assert metrics_bad["chapters"][0]["ambient_drift"] is True
    assert set(metrics_bad["chapters"][0]["chrome_hits"]) >= {"ACT II", "TIME →"}
    assert metrics_bad["wide_spread_motion_frames"] >= lint.ATTENTION_WIDE_MOTION_MAX

    bad_findings = lint.attention([seen_bad])
    says = [f["says"] for f in bad_findings]
    assert all(f["rule"] == "attention" for f in bad_findings)
    assert any("redundant chrome" in s for s in says), says
    assert any("high on-screen text density" in s for s in says), says
    assert any("ambient/background motion" in s for s in says), says
    assert any("simultaneous distant multi-zone motion" in s for s in says), says

    good_scene = '''
from film import ui

CUES = ("step1", "step2", "step3")

def render_svg(t, cues, look):
    pal = ui.palette_for(look)
    p1 = ui.prog(t, cues["step1"], 0.25, ui.EASE_OUT_EXPO)
    p2 = ui.prog(t, cues["step2"], 0.25, ui.EASE_OUT_EXPO)
    p3 = ui.prog(t, cues["step3"], 0.25, ui.EASE_OUT_EXPO)
    op_a = ui.spotlight(1.0 - p2)
    op_b = ui.spotlight(p2 * (1.0 - p3))
    parts = [
        f'<g opacity="{op_a:.3f}">'
        + ui.surface_box(360, 260, 480, 220, rx=12, fill=pal.surface_1, ring=pal.ring_default)
        + ui.text_el(400, 340, "Account 2", 30, pal.ink_primary)
        + ui.text_el(400, 420, "$500", 52, pal.ink_primary, mono=True)
        + "</g>",
        f'<g opacity="{op_b:.3f}">'
        + ui.axis_wall(960, 180, 860, pal.accent, p2)
        + ui.text_el(960, 152, "tx 12", 28, pal.ink_primary, anchor="middle", mono=True)
        + "</g>",
    ]
    if p3 > 0.01:
        parts.append(ui.check_mark(1140, 420, pal.positive, size=18.0, opacity=p3))
        parts.append(ui.text_el(1164, 430, "Visible", 28, pal.positive, opacity=p3))
    return ui.svg_doc("\\n".join(parts), ground=pal.ground)
'''
    seen_good = _make_seen(good_scene)
    metrics_good = lint.attention_metrics([seen_good])
    assert metrics_good["words_avg"] < 15.0
    assert metrics_good["calm_hold_pct"] >= 60.0
    assert lint.attention([seen_good]) == []


def test_find_phrase_exact_whole_token_and_normalization() -> None:
    toks = [
        {"w": "The", "s": 0.0, "e": 0.12},
        {"w": "snapshot", "s": 0.14, "e": 0.45},
        {"w": "wall", "s": 0.48, "e": 0.72},
        {"w": "blocks", "s": 0.75, "e": 1.05},
        {"w": "Worker", "s": 1.08, "e": 1.35},
        {"w": "B's", "s": 1.36, "e": 1.58},
        {"w": "transaction", "s": 1.62, "e": 2.02},
        {"w": "twelve,", "s": 2.04, "e": 2.35},
        {"w": "then", "s": 2.40, "e": 2.58},
        {"w": "all", "s": 2.60, "e": 2.78},
        {"w": "workers", "s": 2.80, "e": 3.12},
        {"w": "resume.", "s": 3.15, "e": 3.55},
    ]

    # Exact whole-token match: "all" MUST NOT match "wall" at 0.48s; it matches "all" at 2.60s.
    span_all = words.find_phrase(toks, "all")
    assert span_all.start == pytest.approx(2.60)
    assert span_all.end == pytest.approx(2.78)
    assert span_all.phrase == "all"

    # Possessive normalization: "Worker B's" -> "worker b".
    span_wb = words.find_phrase(toks, "worker b")
    assert span_wb.start == pytest.approx(1.08)
    assert span_wb.end == pytest.approx(1.58)

    # Number-word normalization: "transaction twelve," -> "transaction 12".
    span_tx12 = words.find_phrase(toks, "transaction 12")
    assert span_tx12.start == pytest.approx(1.62)
    assert span_tx12.end == pytest.approx(2.35)

    # Aliases match cleanly; missing and ambiguous matches raise ValueError.
    span_alias = words.find_phrase(toks, "tx 12", aliases=("transaction 12",))
    assert span_alias.start == pytest.approx(1.62)

    with pytest.raises(ValueError, match="not found"):
        words.find_phrase(toks, "wa")  # substring of "wall" must fail!

    dup_toks = [
        {"w": "all", "s": 0.1, "e": 0.2},
        {"w": "and", "s": 0.3, "e": 0.4},
        {"w": "all", "s": 0.5, "e": 0.6},
    ]
    with pytest.raises(ValueError, match="ambiguous"):
        words.find_phrase(dup_toks, "all", occurrence=None)
    assert words.find_phrase(dup_toks, "all", occurrence=2).start == pytest.approx(0.5)


def test_mention_spotlight_prelap_hysteresis_and_dual_clause() -> None:
    from film import ui

    tl = {
        "sentences": [
            {
                "tokens": [
                    {"w": "Worker", "s": 1.00, "e": 1.25},
                    {"w": "B", "s": 1.26, "e": 1.40},
                    {"w": "blocks", "s": 1.45, "e": 1.72},
                    {"w": "behind", "s": 1.74, "e": 1.92},
                    {"w": "Worker", "s": 1.95, "e": 2.15},
                    {"w": "A.", "s": 2.16, "e": 2.30},
                ]
            },
            {
                "tokens": [
                    {"w": "Later,", "s": 4.50, "e": 4.75},
                    {"w": "Worker", "s": 4.80, "e": 5.05},
                    {"w": "A", "s": 5.06, "e": 5.20},
                    {"w": "commits.", "s": 5.25, "e": 5.65},
                ]
            },
        ]
    }
    track = words.extract_entity_mentions(
        tl, {"worker_a": ("worker a",), "worker_b": ("worker b",)}
    )
    assert len(track.intervals) == 3

    # 80 ms pre-lap before Worker B (1.00s): starts rising at 0.92s, fully lit (>= 0.90) by 1.15s.
    assert ui.mention_spotlight(0.80, track, "worker_b") == pytest.approx(ui.DIM_GROUND)
    assert ui.mention_spotlight(0.95, track, "worker_b") > ui.DIM_GROUND + 0.10
    assert ui.mention_spotlight(1.15, track, "worker_b") >= 0.95
    # Worker A is NOT spoiled early at 1.15s before its own noun onset (1.95s).
    assert ui.mention_spotlight(1.15, track, "worker_a") == pytest.approx(ui.DIM_GROUND)

    # Dual-mention causal clause (Worker B @ 1.00s, Worker A @ 1.95s, dt=0.95s <= 1.20s):
    # at 2.10s BOTH Worker B and Worker A stay lit together without strobing.
    assert ui.mention_spotlight(2.10, track, "worker_b") >= 0.95
    assert ui.mention_spotlight(2.10, track, "worker_a") >= 0.95

    # Later single mention of Worker A (4.80s): Worker A lights >= 0.95 by 4.95s while Worker B dims cleanly to 0.18!
    assert ui.mention_spotlight(4.95, track, "worker_a") >= 0.95
    assert ui.mention_spotlight(4.95, track, "worker_b") <= 0.20


def test_referent_sync_anti_goodhart_lag_and_pass() -> None:
    from film import scene

    look = cast.look(story.Plan("Workers", "r", "1", "matte | calm", {}, {}, ()))

    def _build_seen(scene_src: str) -> lint.Seen:
        sc = scene.parse("workers", "two workers", scene_src, look=look)
        fig = figure.from_scene(sc)
        plan = story.Plan(
            "Workers", "r", "1", "matte | calm", {}, {},
            (story.Head(1, "Worker sync", (), "blank", "done"),),
            figures={"workers": fig},
        )
        ch = story.parse_chapter(
            "B First | F workers\n"
            "S Worker A starts reading the balance cleanly.\n"
            "> workers.cue wa_verb @reading\n"
            "\n"
            "B Second | F workers\n"
            "S Worker B updates the row after a pause.\n"
            "> workers.cue wb_noun @Worker\n"
            "> workers.cue wb_verb @updates\n"
            "\n"
            "B Third | F workers\n"
            "S Finally Worker A finishes the check.\n"
            "> workers.cue wa_end @Worker\n",
            plan, 1, "", on_disk=True, text_min=stage.FLOOR,
        )
        sp = [
            words.Spoken(
                None,
                tuple(0.30 * i for i in range(len(story.split_words(s.text)))),
                tuple(0.30 * i + 0.22 for i in range(len(story.split_words(s.text)))),
                _n_samples=int(2.6 * words.RATE),
            )
            for s in ch.sentences
        ]
        tl = stage.stage(ch, plan, {}, sp, look, text_min=stage.FLOOR, allow_shortfall=True)
        return lint.Seen(plan, ch, tl, {}, 0.0, sp, words.LOCAL, text_min=stage.FLOOR)

    # 1) Goodhart test: leaving BOTH Worker A and Worker B at 1.0 MUST FAIL!
    goodhart_scene = '''
from film import ui

CUES = ("wa_verb", "wb_noun", "wb_verb", "wa_end")
ENTITIES = {"worker_a": ("worker a",), "worker_b": ("worker b",)}

def render_svg(t, cues, look):
    pal = ui.palette_for(look)
    body = "\\n".join([
        ui.text_el(300, 360, "Worker A", 40, pal.ink_primary),
        ui.text_el(1200, 360, "Worker B", 40, pal.ink_primary),
    ])
    return ui.svg_doc(body, ground=pal.ground)
'''
    gh_findings = lint.referent_sync([_build_seen(goodhart_scene)])
    assert gh_findings and any("competing peer" in f["says"] for f in gh_findings), gh_findings

    # 2) +400 ms verb-lag test: Worker B lights only at wb_verb (~+0.60s after "Worker B" noun) -> MUST FAIL with ms lag!
    lag_scene = '''
from film import ui

CUES = ("wa_verb", "wb_noun", "wb_verb", "wa_end")
ENTITIES = {"worker_a": ("worker a",), "worker_b": ("worker b",)}

def render_svg(t, cues, look):
    pal = ui.palette_for(look)
    # Worker B waits for wb_verb (2 words = +0.60s late!)
    p_b = ui.window_focus(t, cues["wb_verb"], cues["wa_end"] - 0.15, fade_in=0.12, fade_out=0.18)
    p_a = 1.0 - p_b
    body = "\\n".join([
        ui.text_el(300, 360, "Worker A", 40, pal.ink_primary, opacity=ui.spotlight(p_a)),
        ui.text_el(1200, 360, "Worker B", 40, pal.ink_primary, opacity=ui.spotlight(p_b)),
    ])
    return ui.svg_doc(body, ground=pal.ground)
'''
    lag_findings = lint.referent_sync([_build_seen(lag_scene)])
    assert any("worker_b" in f["says"] and "ms lag" in f["says"] for f in lag_findings), lag_findings

    # 3) Clean 80 ms pre-lap + 0.18 dimmed peer scene -> MUST PASS with 0 findings!
    clean_scene = '''
from film import ui

CUES = ("wa_verb", "wb_noun", "wb_verb", "wa_end")
ENTITIES = {"worker_a": ("worker a",), "worker_b": ("worker b",)}

def render_svg(t, cues, look):
    pal = ui.palette_for(look)
    # Spotlight leads noun onset by 80 ms; competing peer drops to 0.18 before +150 ms.
    p_b = ui.window_focus(t, cues["wb_noun"] - 0.08, cues["wa_end"] - 0.25, fade_in=0.12, fade_out=0.18)
    p_a = 1.0 - p_b
    body = "\\n".join([
        ui.text_el(300, 360, "Worker A", 40, pal.ink_primary, opacity=ui.spotlight(p_a)),
        ui.text_el(1200, 360, "Worker B", 40, pal.ink_primary, opacity=ui.spotlight(p_b)),
    ])
    return ui.svg_doc(body, ground=pal.ground)
'''
    assert lint.referent_sync([_build_seen(clean_scene)]) == []

    # 4) Audited exception honors typed reason; invalid/blanket reason is refused by scene.parse!
    exc_scene = lag_scene.replace(
        'ENTITIES = {"worker_a": ("worker a",), "worker_b": ("worker b",)}',
        'ENTITIES = {"worker_a": ("worker a",), "worker_b": ("worker b",)}\n'
        'REFERENT_EXCEPTIONS = [("worker_b", 2, "contrast", "deliberately contrasted against Worker A")]',
    )
    assert lint.referent_sync([_build_seen(exc_scene)]) == []

    bad_exc_scene = lag_scene.replace(
        'ENTITIES = {"worker_a": ("worker a",), "worker_b": ("worker b",)}',
        'ENTITIES = {"worker_a": ("worker a",), "worker_b": ("worker b",)}\n'
        'REFERENT_EXCEPTIONS = [("worker_b", 2, "ignore_all", "blanket")]',
    )
    with pytest.raises(story.Refusal, match="no blanket suppressions"):
        scene.parse("workers", "bad exc", bad_exc_scene, look=look)


def test_depth_and_concept_budget_runtime_sizing() -> None:
    assert story.minutes_for_depth("quick", None) == 3.0
    assert story.minutes_for_depth("mechanism", None) == 5.0
    assert story.minutes_for_depth("deep", None) == 9.0
    assert story.minutes_for_depth("quick", 6.0) == 6.0  # explicit --minutes ceiling overrides

    tight = story.estimate_concept_budget(1)
    assert tight.depth == "quick"
    assert 2.0 <= tight.recommended_minutes <= 4
    assert tight.advisory is None

    padded = story.estimate_concept_budget(1, depth="mechanism")
    assert padded.advisory is not None and "do not pad" in padded.advisory

    heavy = story.estimate_concept_budget(4, cases=2, cures=2, depth="mechanism")
    assert heavy.advisory is not None and "two-part" in heavy.advisory
    assert heavy.min_minutes >= 7.0


def test_tactile_moments_primitives_and_resvg_render(tmp_path: Path) -> None:
    import xml.etree.ElementTree as ET

    from film import moments, scene, ui
    from film.pictures import frames

    # Re-export parity between film.moments and film.ui
    for name in (
        "lin",
        "linear_progress",
        "damped_recoil",
        "odometer_slot",
        "mechanical_padlock",
        "stroke_check",
        "stroke_cross",
        "morph_status_pill",
        "square_trace",
        "launch_packet",
    ):
        assert getattr(ui, name) is getattr(moments, name)

    # lin / linear_progress clamping and zero-duration step
    assert ui.lin(0.5, 1.0, 0.64) == 0.0
    assert ui.lin(1.32, 1.0, 0.64) == pytest.approx(0.5)
    assert ui.lin(2.0, 1.0, 0.64) == 1.0
    assert ui.lin(1.0, 1.0, 0.0) == 1.0
    assert ui.lin(0.99, 1.0, 0.0) == 0.0

    # damped_recoil settles dead-still outside (t0, t0 + dur)
    assert ui.damped_recoil(1.0, 1.0) == 0.0
    assert ui.damped_recoil(1.28, 1.0) == 0.0
    assert ui.damped_recoil(2.0, 1.0) == 0.0
    assert abs(ui.damped_recoil(1.03, 1.0)) > 0.5
    assert abs(ui.damped_recoil(1.20, 1.0)) < abs(ui.damped_recoil(1.03, 1.0))

    # Zero output when opacity <= 0.005 (and when p <= 0.005 for drawn glyphs/traces)
    assert ui.odometer_slot(100, 100, "?", "7", 0.5, 38, ui.INK_PRIMARY, ui.ACCENT, "c1", opacity=0.004) == ""
    assert ui.mechanical_padlock(100, 100, ui.ACCENT, ui.ACCENT_FILL, 0.5, opacity=0.004) == ""
    assert ui.stroke_check(100, 100, ui.POSITIVE, ui.POSITIVE_FILL, 0.004) == ""
    assert ui.stroke_check(100, 100, ui.POSITIVE, ui.POSITIVE_FILL, 0.5, opacity=0.004) == ""
    assert ui.stroke_cross(100, 100, ui.WARN, ui.WARN_FILL, 0.004) == ""
    assert ui.morph_status_pill(300, 100, "a", "b", 0.5, 90, 120, ui.INK_PRIMARY, ui.ACCENT, ui.ACCENT_FILL, ui.ACCENT_RING, "p1", opacity=0.004) == ""
    assert ui.square_trace(100, 100, 140, 40, 8, ui.ACCENT, 0.004) == ""
    assert ui.launch_packet(100, 200, 400, 0.01, "SET", ui.ACCENT, ui.ACCENT_FILL) == ""
    assert ui.launch_packet(100, 200, 400, 0.99, "SET", ui.ACCENT, ui.ACCENT_FILL) == ""

    # Odometer slot: upward (+1) and downward (-1), arbitrary string pairs, tabular-nums
    for old_s, new_s, d_dir in (("?", "7", 1.0), ("$100", "$200", 1.0), ("v1", "v2", -1.0)):
        frag = ui.odometer_slot(220, 300, old_s, new_s, 0.5, 42, ui.INK_SECONDARY, ui.POSITIVE, f"odo-{old_s}", direction=d_dir, anchor="middle")
        assert 'font-variant-numeric="tabular-nums"' in frag
        assert old_s in frag and new_s in frag

    # Mechanical padlock: unlocked (-34 deg, -7 px) -> locked (0 deg, 0 px) + snap settle
    pad_open = ui.mechanical_padlock(200, 200, ui.ACCENT, ui.ACCENT_FILL, 0.0)
    pad_closed = ui.mechanical_padlock(200, 200, ui.ACCENT, ui.ACCENT_FILL, 1.0, impact_t=0.04)
    assert "rotate(-34.00 -7 -4)" in pad_open
    assert "translate(0,-7.00)" in pad_open
    assert "rotate(0.00 -7 -4)" in pad_closed
    assert "translate(200.00,200.00)" not in pad_closed  # vertical settle active at impact_t=0.04

    # Square trace settles to calm 0.50 ring at p=1.0
    settled_trace = ui.square_trace(100, 100, 180, 44, 10, ui.ACCENT, 1.0)
    assert 'opacity="0.500"' in settled_trace

    # Sandboxed procedural scene importing both `from film.ui import ...` and `from film import moments`
    look = cast.look(story.Plan("Tactile test", "One slot.", "7 -> 8.", "matte | crisp", {}, {}, ()))
    src = '''
from film import moments, ui
from film.ui import (
    damped_recoil,
    launch_packet,
    lin,
    mechanical_padlock,
    morph_status_pill,
    odometer_slot,
    square_trace,
    stroke_check,
    stroke_cross,
)

CUES = ("roll", "lock", "check")

def render_svg(t, cues, look):
    pal = ui.palette_for(look)
    p_roll = lin(t, 0.10, 0.64)
    p_lock = moments.lin(t, 0.90, 0.64)
    p_chk = lin(t, 1.70, 0.64)
    dx = damped_recoil(t, 0.14, amp=2.4, dur=0.28)
    parts = [
        ui.surface_box(180 + dx, 180, 620, 220, rx=10, fill=pal.surface_1, ring=pal.ring_default),
        odometer_slot(260 + dx, 310, "7", "8", p_roll, 48, pal.ink_primary, pal.positive, "demo-odo"),
        mechanical_padlock(460, 290, pal.accent, pal.accent_fill, p_lock, scale=1.2, impact_t=t - 1.54),
        stroke_check(620, 290, pal.positive, pal.positive_fill, p_chk, r=16.0),
        stroke_cross(680, 290, pal.warn, pal.warn_fill, p_chk, r=16.0),
        morph_status_pill(770, 220, "idle", "locked", p_lock, 90, 124, pal.ink_secondary, pal.accent, pal.accent_fill, ui.ACCENT_RING, "demo-pill"),
        square_trace(560, 440, 200, 48, 10, pal.accent, p_chk),
        launch_packet(480, 420, 640, lin(t, 0.20, 0.60), "SET 8", pal.accent, pal.accent_fill),
    ]
    return ui.svg_doc("\\n".join(p for p in parts if p), ground=pal.ground)
'''
    sc = scene.parse("demo", "tactile showcase", src, look=look)
    for t_probe in (0.0, 0.42, 1.22, 2.02, 2.60):
        svg_out = scene.render_svg(sc, t_probe, {}, look)
        ET.fromstring(svg_out)  # strictly valid XML

    # Real film-raster (resvg) rasterization check on a mid-motion frame
    png_out = tmp_path / "tactile_mid.png"
    frames._png(scene.render_svg(sc, 0.42, {}, look), png_out)
    assert png_out.is_file() and png_out.stat().st_size > 2000


def test_tactile_one_move_per_beat_and_compact_square_trace_lint() -> None:
    from film import scene

    look = cast.look(story.Plan("Tactile restraint", "One tactile move per beat.", "7 -> 8.", "matte | crisp", {}, {}, ()))

    def _run_attention(scene_src: str) -> list[lint.FindingDict]:
        sc = scene.parse("demo", "tactile board", scene_src, look=look)
        fig = figure.from_scene(sc)
        plan = story.Plan(
            "Tactile restraint", "One tactile move per beat.", "7 -> 8.", "matte | crisp", {}, {},
            (story.Head(1, "Show one move per beat", (), "blank", "done"),),
            figures={"demo": fig},
        )
        ch = story.parse_chapter(
            "B Counter | F demo\n"
            "S Worker A updates the counter from seven to eight.\n"
            "> demo.cue roll @updates\n"
            "\n"
            "B Lock | F demo\n"
            "S Then the lock snaps shut cleanly.\n"
            "> demo.cue lock @lock\n"
            "\n"
            "B Done | F demo\n"
            "S The counter holds steady after settling.\n"
            "> hold\n",
            plan, 1, "", on_disk=True, text_min=stage.FLOOR,
        )
        sp = [
            words.Spoken(
                None,
                tuple(0.28 * i for i in range(len(story.split_words(s.text)))),
                tuple(0.28 * i + 0.22 for i in range(len(story.split_words(s.text)))),
                _n_samples=int(2.6 * words.RATE),
            )
            for s in ch.sentences
        ]
        tl = stage.stage(ch, plan, {}, sp, look, text_min=stage.FLOOR, allow_shortfall=True)
        seen = lint.Seen(plan, ch, tl, {}, 0.0, sp, words.LOCAL, text_min=stage.FLOOR)
        return lint.attention([seen])

    # 1) Clean One-Move-Per-Beat + compact square_trace (180x44) -> 0 attention findings!
    clean_src = '''
from film import ui

CUES = ("roll", "lock")

def render_svg(t, cues, look):
    pal = ui.palette_for(look)
    p_roll = ui.lin(t, cues["roll"], 0.64)
    p_lock = ui.lin(t, cues["lock"], 0.64)
    parts = [
        ui.surface_box(200, 220, 560, 200, rx=10, fill=pal.surface_1, ring=pal.ring_default),
        ui.odometer_slot(260, 340, "7", "8", p_roll, 48, pal.ink_primary, pal.positive, "clean-odo"),
        ui.mechanical_padlock(640, 320, pal.accent, pal.accent_fill, p_lock),
        ui.square_trace(560, 250, 180, 44, 10, pal.accent, 1.0 if t >= cues["lock"] + 0.70 else 0.0),
    ]
    return ui.svg_doc("\\n".join(p for p in parts if p), ground=pal.ground)
'''
    assert _run_attention(clean_src) == []

    # 2) Oversized square_trace on a full 680x210 card -> MUST FAIL!
    wide_trace_src = clean_src.replace(
        'ui.square_trace(560, 250, 180, 44, 10, pal.accent, 1.0 if t >= cues["lock"] + 0.70 else 0.0)',
        'ui.square_trace(200, 220, 680, 210, 10, pal.accent, ui.lin(t, cues["lock"] + 0.70, 0.64))',
    )
    wide_findings = _run_attention(wide_trace_src)
    assert any("oversized square_trace" in f["says"] for f in wide_findings), wide_findings

    # 3) Simultaneous hero odometer + competing peripheral pill morph -> MUST FAIL!
    competing_src = '''
from film import ui

CUES = ("roll", "lock")

def render_svg(t, cues, look):
    pal = ui.palette_for(look)
    p_roll = ui.lin(t, cues["roll"], 0.64)
    parts = [
        ui.surface_box(200, 220, 560, 200, rx=10, fill=pal.surface_1, ring=pal.ring_default),
        ui.odometer_slot(260, 340, "7", "8", p_roll, 48, pal.ink_primary, pal.positive, "bad-odo"),
        ui.morph_status_pill(730, 260, "writing", "committed", p_roll, 104, 136, pal.ink_secondary, pal.positive, pal.positive_fill, ui.POSITIVE_RING, "bad-pill"),
    ]
    return ui.svg_doc("\\n".join(p for p in parts if p), ground=pal.ground)
'''
    comp_findings = _run_attention(competing_src)
    assert any("One-Move-Per-Beat" in f["says"] for f in comp_findings), comp_findings


def test_motivated_camera_primitives_and_header_fade(tmp_path: Path) -> None:
    import xml.etree.ElementTree as ET

    from film import moments, scene, ui
    from film.pictures import frames

    for name in (
        "CAMERA_MOVE_DUR",
        "CAMERA_ZOOM_MIN",
        "CAMERA_ZOOM_MAX",
        "camera_state",
        "camera_group_open",
        "header_opacity",
        "set_camera_zoom",
        "minimal_header",
    ):
        assert getattr(ui, name) is getattr(moments, name)

    kfs = [
        (1.0, 1400.0, 380.0, 1.40),
        (3.5, 960.0, 540.0, 1.0),
    ]
    # Before first keyframe: wide dead-still
    assert ui.camera_state(0.5, kfs) == (960.0, 540.0, 1.0, False)
    assert ui.camera_group_open(960.0, 540.0, 1.0, False) == ""

    # Exact midpoint of 0.75 s symmetric cubic ease: halfway & moving
    cx, cy, z, mv = ui.camera_state(1.375, kfs, move_dur=0.75)
    assert mv is True
    assert cx == pytest.approx(1180.0, abs=0.5)
    assert cy == pytest.approx(460.0, abs=0.5)
    assert z == pytest.approx(1.20, abs=0.005)
    open_mv = ui.camera_group_open(cx, cy, z, mv)
    assert 'data-camera="1"' in open_mv and 'data-camera-moving="1"' in open_mv

    # Settled dead-still hold after move_dur (zero drift across hold)
    st_a = ui.camera_state(1.80, kfs, move_dur=0.75)
    st_b = ui.camera_state(3.40, kfs, move_dur=0.75)
    assert st_a == (1400.0, 380.0, 1.40, False)
    assert st_b == st_a
    open_rest = ui.camera_group_open(*st_a)
    assert 'data-camera="1"' in open_rest and 'data-camera-moving="0"' in open_rest
    # Verify exact screen-center mapping: cx * z + tx == 960, cy * z + ty == 540
    assert f"translate({960.0 - 1400.0 * 1.40:.2f},{540.0 - 380.0 * 1.40:.2f}) scale(1.4000)" in open_rest

    # Pull-back completes cleanly to wide home
    assert ui.camera_state(4.30, kfs, move_dur=0.75) == (960.0, 540.0, 1.0, False)

    # Header opacity fades cleanly out once zoomed (both stateless and context-stateful)
    assert ui.header_opacity(1.0) == 1.0
    assert 0.0 < ui.header_opacity(1.08) < 1.0
    assert ui.header_opacity(1.30) == 0.0
    ui.set_camera_zoom(1.40)
    try:
        assert ui.header_opacity() == 0.0
        assert ui.minimal_header("Two workers, one counter") == ""
    finally:
        ui.set_camera_zoom(1.0)
    assert ui.header_opacity() == 1.0
    assert "Two workers, one counter" in ui.minimal_header("Two workers, one counter", z=1.0)

    # Sandboxed procedural scene + real resvg render of a zoomed rest shot
    look = cast.look(story.Plan("Camera test", "Zoom cleanly.", "7 -> 8", "matte | crisp", {}, {}, ()))
    src = '''
from film.ui import (
    GROUND,
    INK_PRIMARY,
    POSITIVE,
    RING_DEFAULT,
    SURFACE_1,
    camera_group_open,
    camera_state,
    minimal_header,
    odometer_slot,
    lin,
    surface_box,
    svg_doc,
    text_el,
)

CUES = ("zoom_in", "roll")

def render_svg(t, cues, look):
    kfs = [(0.5, 1360.0, 440.0, 1.40), (3.0, 960.0, 540.0, 1.0)]
    cx, cy, z, mv = camera_state(t, kfs, move_dur=0.75)
    parts = [
        minimal_header("Overview title", z=z),
        surface_box(160, 260, 420, 220, rx=10, fill=SURFACE_1, ring=RING_DEFAULT),
        text_el(200, 360, "Left panel", 28, INK_PRIMARY),
        surface_box(1120, 320, 480, 240, rx=10, fill=SURFACE_1, ring=RING_DEFAULT),
        text_el(1160, 390, "Right panel", 28, INK_PRIMARY),
        odometer_slot(1160, 480, "7", "8", lin(t, 1.40, 0.64), 48, INK_PRIMARY, POSITIVE, "cam-odo"),
    ]
    body = "\\n".join(p for p in parts if p)
    cam = camera_group_open(cx, cy, z, mv)
    if cam:
        body = f"{cam}\\n{body}\\n</g>"
    return svg_doc(body, ground=GROUND)
'''
    sc = scene.parse("camdemo", "camera demo", src, look=look)
    for tp in (0.1, 0.85, 1.70, 3.30, 4.0):
        ET.fromstring(scene.render_svg(sc, tp, {}, look))
    png_out = tmp_path / "camera_zoom_rest.png"
    frames._png(scene.render_svg(sc, 1.70, {}, look), png_out)
    assert png_out.is_file() and png_out.stat().st_size > 1500


def test_zoomed_rest_bounds_and_change_blindness_lint() -> None:
    from film import scene

    look = cast.look(story.Plan("Camera lint", "Zoom cleanly.", "7 -> 8", "matte | crisp", {}, {}, ()))

    def _build(scene_src: str) -> lint.Seen:
        sc = scene.parse("cam", "camera board", scene_src, look=look)
        fig = figure.from_scene(sc)
        plan = story.Plan(
            "Camera lint", "Zoom cleanly.", "7 -> 8", "matte | crisp", {}, {},
            (story.Head(1, "Zoom into right panel", (), "blank", "done"),),
            figures={"cam": fig},
        )
        ch = story.parse_chapter(
            "B Wide | F cam\n"
            "S First we see both panels side by side.\n"
            "> cam.cue wide @First\n"
            "\n"
            "B Zoom | F cam\n"
            "S Next the camera moves in and the counter rolls.\n"
            "> cam.cue roll @rolls\n"
            "\n"
            "B Return | F cam\n"
            "S Finally we pull out to the full map.\n"
            "> hold\n",
            plan, 1, "", on_disk=True, text_min=stage.FLOOR,
        )
        sp = [
            words.Spoken(
                None,
                tuple(0.28 * i for i in range(len(story.split_words(s.text)))),
                tuple(0.28 * i + 0.22 for i in range(len(story.split_words(s.text)))),
                _n_samples=int(2.8 * words.RATE),
            )
            for s in ch.sentences
        ]
        tl = stage.stage(ch, plan, {}, sp, look, text_min=stage.FLOOR, allow_shortfall=True)
        return lint.Seen(plan, ch, tl, {}, 0.0, sp, words.LOCAL, text_min=stage.FLOOR)

    # 1) Clean motivated zoom: camera moves strictly BEFORE `roll` fires, holds dead-still during `roll`,
    #    left panel sits wholly outside [0..1920] when zoomed, right panel sits wholly inside, header fades out.
    clean_src = '''
from film import ui

CUES = ("wide", "roll")

def render_svg(t, cues, look):
    pal = ui.palette_for(look)
    t_roll = cues["roll"]
    kfs = [
        (t_roll - 0.90, 1400.0, 440.0, 1.40),
        (t_roll + 0.85, 960.0, 540.0, 1.0),
    ]
    cx, cy, z, mv = ui.camera_state(t, kfs, move_dur=0.75)
    parts = [
        ui.minimal_header("Two panels", z=z),
        ui.surface_box(140, 260, 420, 220, rx=10, fill=pal.surface_1, ring=pal.ring_default),
        ui.text_el(180, 360, "Left panel", 28, pal.ink_primary),
        ui.surface_box(1140, 320, 520, 240, rx=10, fill=pal.surface_1, ring=pal.ring_default),
        ui.text_el(1180, 390, "Right panel", 28, pal.ink_primary),
        ui.odometer_slot(1180, 490, "7", "8", ui.lin(t, t_roll, 0.64), 48, pal.ink_primary, pal.positive, "ok-odo"),
    ]
    body = "\\n".join(p for p in parts if p)
    cam = ui.camera_group_open(cx, cy, z, mv)
    if cam:
        body = f"{cam}\\n{body}\\n</g>"
    return ui.svg_doc(body, ground=pal.ground)
'''
    clean_seen = _build(clean_src)
    assert lint.figure_craft([clean_seen]) == []
    assert lint.attention([clean_seen]) == []

    # 2) TASTE 8.4 violation: label sits cleanly inside [650..910] on wide frames,
    #    but straddles x=0 (-90..+274) at zoomed rest -> MUST FAIL figure_craft!
    clipped_src = clean_src.replace(
        'ui.text_el(1180, 390, "Right panel", 28, pal.ink_primary)',
        'ui.text_el(650, 390, "Edge clipped label", 28, pal.ink_primary)',
    )
    clip_findings = lint.figure_craft([_build(clipped_src)])
    assert any("clipped active text in zoomed shot" in f["says"] for f in clip_findings), clip_findings

    # 3) Change-blindness violation: camera moves WHILE odometer_slot is active -> MUST FAIL attention!
    clash_src = clean_src.replace(
        "(t_roll - 0.90, 1400.0, 440.0, 1.40)",
        "(t_roll - 0.10, 1400.0, 440.0, 1.40)",
    )
    clash_findings = lint.attention([_build(clash_src)])
    assert any("change-blindness violation" in f["says"] for f in clash_findings), clash_findings


def test_contact_sound_seeded_variation_and_emphasis_tiers() -> None:
    from film import scene, sound, walkthrough

    # 1) Seeded deterministic micro-variation: reproducible per (kind, index), distinct across indices
    v0_a = sound.contact_variation("lock", 0)
    v0_b = sound.contact_variation("lock", 0)
    v1 = sound.contact_variation("lock", 1)
    assert v0_a == v0_b
    assert v0_a != v1
    assert 0.985 <= v0_a[0] <= 1.015
    assert 0.85 <= v0_a[1] <= 1.16

    # 2) Emphasis tiers rearrange recorded CC0 layers (subtle < normal < strong energy/low-end; zero clipping)
    sub, _ = sound.render_contact("lock", emphasis="subtle", index=0)
    norm, _ = sound.render_contact("lock", emphasis="normal", index=0)
    strong, _ = sound.render_contact("lock", emphasis="strong", index=0)
    assert float(np.abs(strong).max()) <= 0.92 + 1e-6
    assert sound.active_window_rms(sub) < sound.active_window_rms(norm) < sound.active_window_rms(strong)
    # Strong emphasis adds real low-frequency (<260 Hz) recorded body energy vs subtle
    def _low_energy(x: np.ndarray) -> float:
        freqs = np.fft.rfftfreq(len(x), 1.0 / sound.RATE)
        spec = np.abs(np.fft.rfft(x)) ** 2
        return float(spec[freqs < 260.0].sum()) / max(1, len(x))
    assert _low_energy(strong) > _low_energy(sub) * 2.0

    # 3) parse_contact_kind + scene.sounds() tuple & suffixed emphasis + figure data-sound="lock:strong"
    assert sound.parse_contact_kind("lock") == ("lock", "normal")
    assert sound.parse_contact_kind("lock:strong") == ("lock", "strong")
    assert sound.parse_contact_kind("click:subtle") == ("click", "subtle")
    with pytest.raises(ValueError):
        sound.parse_contact_kind("lock:mega")

    look = cast.look(story.Plan("Sound test", "r", "1", "matte | crisp", {}, {}, ()))
    src = '''
from film import ui
def render_svg(t, cues, look):
    return ui.svg_doc(ui.surface_box(200, 200, 400, 200))
def contact_sounds(cues):
    return {
        "locks": [(1.0, "subtle"), (2.5, "strong")],
        "clicks": [0.5, (1.5, "subtle")],
        "stamps_strong": [3.0],
    }
'''
    sc = scene.parse("snd", "sound test", src, look=look)
    keys, enters, clicks, contacts = scene.sounds(sc, {}, look)
    assert keys == () and enters == ()
    assert clicks == (0.5,)
    assert contacts == (("lock:subtle", 1.0), ("click:subtle", 1.5), ("lock:strong", 2.5), ("stamp:strong", 3.0))

    svg_emph = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">'
        '<rect id="gate" x="200" y="200" width="300" height="200" fill="surface" stroke="ring" data-sound="lock:strong"/>'
        "</svg>"
    )
    fig = figure.parse("gatefig", "a lock gate", svg_emph, look)
    assert fig.sounds == {"gate": "lock:strong"}

    # 4) Walkthrough HTML ships zero-asset layered Web Audio synth + Sound toggle
    deck = walkthrough.WalkthroughDeck(
        title="Sound check",
        granularity="sentence",
        theme="night",
        look_name="matte | crisp",
        palette=walkthrough.resolve_palette(look, "night"),
        chapters=("Ch 1",),
        steps=(
            walkthrough.WalkthroughStep(
                index=0, kind="sentence", chapter=1, chapter_title="Ch 1", beat=0,
                beat_heading="Step 1", sentence=0, caption="First step.", card_text="",
                settled_seconds=1.0, frame_index=30,
                svg='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080"><rect width="1920" height="1080" fill="#0B0B0D"/></svg>',
            ),
        ),
    )
    html_out = walkthrough.render_html(deck, embed_fonts=False)
    assert 'id="sound-toggle"' in html_out
    assert "uiSound" in html_out and "AudioContext" in html_out


def test_prototype_h_hardware_and_shelf_primitives(tmp_path: Path) -> None:
    import xml.etree.ElementTree as ET

    from film import icons, scene, ui
    from film.pictures import frames

    for name in (
        "server_tower_glyph",
        "pgsql_cylinder",
        "recessed_shelf",
        "compact_db_shelf",
        "ram_chip_glyph",
        "caution_mark",
        "shield_glyph",
    ):
        assert getattr(ui, name) is getattr(icons, name)

    assert ui.server_tower_glyph(100, 100, "Worker A", opacity=0.004) == ""
    assert ui.pgsql_cylinder(200, 700, opacity=0.004) == ""
    assert ui.recessed_shelf(140, 700, 1640, 200, opacity=0.004) == ""
    assert ui.compact_db_shelf(720, opacity=0.004) == ""
    assert ui.ram_chip_glyph(100, 100, opacity=0.004) == ""
    assert ui.caution_mark(100, 100, opacity=0.004) == ""
    assert ui.shield_glyph(100, 100, opacity=0.004) == ""

    look = cast.look(story.Plan("Proto H", "Hardware silhouettes.", "7 -> 8", "matte | crisp", {}, {}, ()))
    src = '''
from film import icons, ui

def render_svg(t, cues, look):
    pal = ui.palette_for(look)
    parts = [
        ui.server_tower_glyph(140, 220, "Worker A", "app-01", pal.accent),
        icons.ram_chip_glyph(420, 260, pal.accent, fill=pal.surface_2),
        ui.caution_mark(520, 260, pal.caution, fill=pal.caution_fill),
        ui.shield_glyph(620, 260, pal.warn, fill=pal.warn_fill, mode="cross"),
        ui.shield_glyph(680, 260, pal.positive, fill=pal.positive_fill, mode="check"),
        ui.recessed_shelf(
            140, 500, 1640, 180,
            dividers=(380, 960),
            fill=pal.surface_1,
            hairline=pal.hairline,
            body=ui.pgsql_cylinder(260, 535, rx=64, ry=15, h=96, label="PGSQL"),
        ),
        ui.compact_db_shelf(740, body=ui.text_el(308, 822, "sales = 8", 44, pal.positive, weight=600, mono=True)),
    ]
    return ui.svg_doc("\\n".join(parts), ground=pal.ground)
'''
    sc = scene.parse("protoh", "prototype H", src, look=look)
    svg_out = scene.render_svg(sc, 0.5, {}, look)
    ET.fromstring(svg_out)
    assert "PGSQL" in svg_out and "Worker A" in svg_out
    png_out = tmp_path / "proto_h.png"
    frames._png(svg_out, png_out)
    assert png_out.is_file() and png_out.stat().st_size > 2000


def test_punctuation_anchored_breaths_and_mid_phrase_silence_audit() -> None:
    from film import qc

    tokens = ("Worker", "A", "commits.", "Worker", "B", "writes", "eight.")
    # Refuses non-punctuation anchors, missing tokens, and final-word anchors
    with pytest.raises(ValueError, match="punctuation"):
        words.resolve_breath_anchors(tokens, [("writes", 1, 0.55)])
    with pytest.raises(ValueError, match="not found"):
        words.resolve_breath_anchors(tokens, [("missing.", 1, 0.55)])
    with pytest.raises(ValueError, match="final word"):
        words.resolve_breath_anchors(tokens, [("eight.", 1, 0.55)])

    resolved = words.resolve_breath_anchors(tokens, [("commits.", 1, 0.55)])
    assert resolved == [(2, 0.55)]

    sr = words.RATE
    t = np.arange(int(3.2 * sr), dtype=np.float32) / sr
    sig = np.zeros_like(t)
    starts = (0.10, 0.42, 0.62, 1.12, 1.48, 1.72, 2.15)
    ends = (0.38, 0.58, 1.00, 1.42, 1.68, 2.08, 2.55)
    for a, b in zip(starts, ends):
        mask = (t >= a) & (t < b)
        sig[mask] = 0.30 * np.sin(2.0 * np.pi * 240.0 * t[mask])

    sp = words.Spoken(sig, starts, ends, _n_samples=len(sig))

    # Clean punctuation-anchored breath: -70 dBFS room tone (not digital zeros) + 0 mid-phrase silence findings!
    breathed = words.insert_breaths_by_anchor(sp, tokens, [("commits.", 1, 0.55)])
    assert breathed.samples is not None
    assert breathed.starts[3] == pytest.approx(1.12 + 0.55, abs=1e-4)
    # Confirm non-zero quiet room tone around the spliced pause (~ -70 dBFS)
    pause_slice = breathed.samples[int(1.10 * sr):int(1.50 * sr)]
    rms = float(np.sqrt(np.mean(pause_slice.astype(np.float64) ** 2)))
    assert 1e-5 < rms < 2e-3
    assert words.audit_mid_phrase_silences(breathed, tokens) == []

    # Drifted integer index splicing after non-punctuation "writes" -> MUST be flagged by audit_mid_phrase_silences & qc!
    drifted = words.insert_breaths(sp, [(5, 0.55)], room_tone_db=-70.0, post_word_valley=True)
    hits = words.audit_mid_phrase_silences(drifted, tokens)
    assert len(hits) == 1
    assert hits[0].word == "writes" and hits[0].next_word == "eight." and hits[0].gap_s >= 0.50

    ch = story.Chapter(
        n=1,
        beats=("One beat.",),
        sentences=(story.Sentence(text=" ".join(tokens), words=tokens, introduces=(), beat=0, changes=()),),
        cards=(),
    )
    faults = qc.audit_chapter_audio(ch, [drifted])
    assert len(faults) == 1 and faults[0].category == "misspoken" and "writes" in faults[0].what


def test_cc0_fault_anomaly_contact_sound() -> None:
    import hashlib
    import json

    from film import scene, sound

    assert sound.FAULT_FILE.is_file()
    prov = json.loads((sound.CONTACT_DIR / "provenance.json").read_text(encoding="utf-8"))
    fault_entry = next(item for item in prov["sounds"] if item["file"] == "fault.wav")
    assert fault_entry["license"] == "CC0-1.0"
    assert fault_entry["sha256"] == hashlib.sha256(sound.FAULT_FILE.read_bytes()).hexdigest()

    assert sound.parse_contact_kind("fault") == ("fault", "normal")
    assert sound.parse_contact_kind("anomaly") == ("fault", "normal")
    assert sound.parse_contact_kind("anomaly:strong") == ("fault", "strong")

    clip_norm, pk_norm = sound.render_contact("fault", "normal", index=0)
    clip_strong, _ = sound.render_contact("anomaly", "strong", index=1)
    assert len(clip_norm) >= int(0.25 * sound.RATE)
    assert 0 <= pk_norm < len(clip_norm)
    assert float(np.abs(clip_strong).max()) <= 0.92 + 1e-6

    look = cast.look(story.Plan("Fault sound", "r", "1", "matte | crisp", {}, {}, ()))
    src = '''
from film import ui
def render_svg(t, cues, look):
    return ui.svg_doc(ui.surface_box(200, 200, 400, 200))
def contact_sounds(cues):
    return {"faults": [1.0], "anomalies_strong": [2.5]}
'''
    sc = scene.parse("flt", "fault test", src, look=look)
    _, _, _, contacts = scene.sounds(sc, {}, look)
    assert contacts == (("fault", 1.0), ("fault:strong", 2.5))

    svg_fault = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">'
        '<rect id="bad" x="200" y="200" width="300" height="200" fill="surface" stroke="ring" data-sound="anomaly:strong"/>'
        "</svg>"
    )
    fig = figure.parse("badfig", "an anomaly box", svg_fault, look)
    assert fig.sounds == {"bad": "anomaly:strong"}
