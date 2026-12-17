"""Cross-chapter stateful figures (`F <id> continue`) and curated technical SVG icon pack."""
from __future__ import annotations

import asyncio
import dataclasses
import struct
from pathlib import Path

import numpy as np
import pytest

from film import cast, figure, folder, icons, make, story, words
from film.pictures import figure as pic_figure, frames, stage

EXPECTED_ICONS = (
    "database",
    "server",
    "browser",
    "queue",
    "lock",
    "cloud",
    "cache",
    "file",
    "terminal",
    "user",
    "key",
    "network",
    "clock",
    "gear",
    "mail",
)

PROBE_DIR = Path("/tank/work/scratch/visually-explain/figures-probe")

ARCH_SVG = """\
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">
  <defs>
    <marker id="arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto">
      <path d="M0 0 L10 5 L0 10 Z" fill="ink"/>
    </marker>
  </defs>

  <text id="status" x="960" y="130" font-size="56" font-weight="600" text-anchor="middle">incoming request</text>

  <g id="client" data-icon="browser" data-x="130" data-y="420" data-size="112">
    <text x="186" y="600" font-size="48" text-anchor="middle">Browser</text>
  </g>

  <path id="req_arrow" data-draw="" d="M 270 476 L 450 476" fill="none" stroke="ink" stroke-width="6"
        marker-end="url(#arrow)"/>

  <g id="gateway" data-icon="server" data-x="470" data-y="420" data-size="112" data-hidden="">
    <text x="526" y="600" font-size="48" text-anchor="middle">API</text>
  </g>

  <g id="auth" data-icon="lock" data-x="486" data-y="220" data-size="80" data-hidden="">
    <text x="526" y="362" font-size="48" text-anchor="middle">Auth</text>
  </g>

  <g id="cache_node" data-icon="cache" data-x="486" data-y="690" data-size="80" data-hidden="">
    <text x="526" y="832" font-size="48" text-anchor="middle">Cache</text>
  </g>

  <path id="queue_arrow" data-draw="" d="M 610 476 L 810 476" fill="none" stroke="ink" stroke-width="6"
        marker-end="url(#arrow)"/>

  <g id="job_queue" data-icon="queue" data-x="830" data-y="420" data-size="112" data-hidden="">
    <text x="886" y="600" font-size="48" text-anchor="middle">Queue</text>
  </g>

  <path id="worker_arrow" data-draw="" d="M 970 476 L 1170 476" fill="none" stroke="ink" stroke-width="6"
        marker-end="url(#arrow)"/>

  <g id="worker" data-icon="gear" data-x="1190" data-y="420" data-size="112" data-hidden="">
    <text x="1246" y="600" font-size="48" text-anchor="middle">Worker</text>
  </g>

  <path id="db_arrow" data-draw="" d="M 1330 476 L 1530 476" fill="none" stroke="ink" stroke-width="6"
        marker-end="url(#arrow)"/>

  <g id="storage" data-icon="database" data-x="1550" data-y="420" data-size="112" data-hidden="">
    <text x="1606" y="600" font-size="48" text-anchor="middle">Database</text>
  </g>

  <g id="packet" data-hidden="">
    <rect x="146" y="300" width="80" height="56" rx="12" fill="accent" stroke="ink" stroke-width="4"/>
    <text x="186" y="344" font-family="Geist Mono" font-size="48" text-anchor="middle" fill="paper">42</text>
  </g>

  <rect id="at_queue" data-place="" x="846" y="300" width="80" height="56"/>
  <rect id="at_db" data-place="" x="1566" y="300" width="80" height="56"/>
</svg>
"""

TWO_CHAPTER_PLAN = """\
T How an asynchronous order pipeline works
R A gateway checks auth and cache, queues the order, and a background worker commits it to storage.
X order 42 arrives at the gateway, misses cache, enters queue slot 1, and commits to storage
L night | crisp, technical
F arch | the end-to-end order pipeline diagram
F summary | a closing note
H 1 The gateway authenticates the request and enqueues order 42. | gateway, cache miss | opens: browser alone | closes: order 42 waiting in the queue
H 2 A background worker drains the queue and commits order 42 to storage. | worker | opens: order 42 in the queue | closes: order 42 stored in the database
"""

SUMMARY_SVG = """\
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">
  <g id="done">
    <rect x="660" y="440" width="600" height="180" rx="16" fill="accent2" stroke="ink" stroke-width="4"/>
    <text x="960" y="548" font-size="52" text-anchor="middle" fill="ink">Order 42 stored</text>
  </g>
</svg>
"""

CH1_TEXT = """\
B The request enters through the gateway.
S A browser sends order forty two to our *gateway*.
> arch.show gateway @gateway
> arch.draw req_arrow @sends
S The gateway verifies the session lock before touching state.
> arch.show auth @lock
> arch.look auth @lock
B The cache misses and the job enters the queue.
S A fast lookup hits a *cache miss* in memory.
> arch.show cache_node @cache
> arch.tint cache_node warn @miss
S So the gateway hands job forty two to the message queue.
> arch.show job_queue, packet @queue
> arch.draw queue_arrow @hands
> arch.move packet -> at_queue @queue
B Chapter one closes with the job buffered.
S The browser can step back while the request waits safely.
> arch.quiet client @step
> arch.write status (queued: 42) @waits
"""

CH2_TEXT = """\
F arch continue
B A worker claims the buffered job.
S A background *worker* pulls order forty two off the queue.
> arch.show worker @worker
> arch.draw worker_arrow @pulls
S It reads the payload and opens a write to storage.
> arch.show storage @storage
> arch.draw db_arrow @opens
B The database commits the record.
S Order forty two moves straight into the database cylinder.
> arch.move packet -> at_db @database
> arch.tint storage accent @database
S The status flips to stored once the commit finishes.
> arch.write status (stored: 42) @stored
B Confirm the final outcome.
S Every earlier piece stays visible for the full picture.
> summary.look done @full
"""


def _speak(s: story.Sentence) -> words.Spoken:
    t, starts, ends = 0.0, [], []
    for w in s.words:
        starts.append(t)
        t += 0.1 + 0.055 * len(w)
        ends.append(t)
        t += 0.05
    n = max(1, int(t * words.RATE))
    return words.Spoken((0.05 * np.sin(np.arange(n) * 0.05)).astype(np.float32), tuple(starts), tuple(ends))


def _png_size(path: Path) -> tuple[int, int]:
    raw = path.read_bytes()
    assert raw[:8] == b"\x89PNG\r\n\x1a\n"
    w, h = struct.unpack(">II", raw[16:24])
    return w, h


# 1. Curated technical SVG icon pack --------------------------------------------------------------


def test_icon_pack_provides_all_15_required_icons_with_allowed_primitives_and_roles() -> None:
    assert set(icons.NAMES) == set(EXPECTED_ICONS)
    assert len(icons.NAMES) == 15

    allowed_tags = figure.SHAPES
    for name in EXPECTED_ICONS:
        spec = icons.get(name)
        assert spec is not None
        assert spec.shapes, f"{name} must define at least one geometric primitive"
        for shape in spec.shapes:
            assert shape.tag in allowed_tags, f"{name}: disallowed tag {shape.tag}"
            attrs = dict(shape.attrs)
            assert attrs.get("fill") in (*cast.TOKENS, "none"), f"{name}: bad fill {attrs.get('fill')!r}"
            assert attrs.get("stroke") in (*cast.TOKENS, "none"), f"{name}: bad stroke {attrs.get('stroke')!r}"
            for k, v in attrs.items():
                assert k in figure.ALLOWED[shape.tag], f"{name}: disallowed attr {k} on {shape.tag}"
                assert "url(" not in v.lower(), f"{name}: external url in {k}"


@pytest.mark.parametrize("look_line", ["night | crisp, technical", "paper | warm, calm"])
def test_every_icon_parses_expands_dims_tints_moves_and_draws_cleanly(look_line: str) -> None:
    cols = 5
    groups: list[str] = []
    for idx, name in enumerate(EXPECTED_ICONS):
        col, row = idx % cols, idx // cols
        x = 140 + col * 340
        y = 140 + row * 310
        groups.append(
            f'  <g id="ic_{name}" data-icon="{name}" data-x="{x}" data-y="{y}" data-size="96">\n'
            f'    <text x="{x + 48}" y="{y + 156}" font-size="48" text-anchor="middle">{name}</text>\n'
            f"  </g>"
        )
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">\n'
        + "\n".join(groups)
        + '\n  <rect id="dock" data-place="" x="1500" y="760" width="140" height="140"/>\n'
        + "</svg>\n"
    )
    look = cast.look(story.Plan("Icons", "R", "1", look_line, {}, {}, ()))
    fig = figure.parse("gallery", "all 15 technical icons", svg, look, text_min=stage.FLOOR)

    # Parse, don't validate: no data-icon attributes survive expansion, and every icon part is a normal <g>.
    for node in fig.root.walk():
        for forbidden in ("data-icon", "data-x", "data-y", "data-size"):
            assert forbidden not in node.attrs
    for name in EXPECTED_ICONS:
        pid = f"ic_{name}"
        assert pid in fig.parts
        box = figure.box_of(fig, list(fig.parts[pid].walk()), fig.matrix)
        assert box[2] >= 70.0 and box[3] >= 70.0
        # Icons are vector illustrations, never stretched like plain rect containers.
        assert not figure.container(fig, pid)

    # Draw untinted, dimmed, tinted, and moved without any special-casing in pictures/figure.py.
    st = figure.initial(fig)
    st = dataclasses.replace(st, quiet=frozenset({"ic_server"}), tint={"ic_database": "accent", "ic_lock": "warn"}, at={"ic_cache": "dock"})
    tr = pic_figure.tracks(fig, (), look.quiet, initial=st)
    svg_out = pic_figure.draw(fig, tr, look, 0.5)
    assert look.colours["accent"] in svg_out
    assert look.colours["warn"] in svg_out
    assert f'opacity="{look.quiet:.3f}"' in svg_out or "opacity=" in svg_out


def test_icon_refusals_catch_unknown_wrong_tag_defs_and_bad_numbers() -> None:
    def parse_svg(body: str) -> figure.Figure:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">\n'
            f"  {body}\n</svg>"
        )
        return figure.parse("bad", "test", svg)

    with pytest.raises(story.Refusal) as e1:
        parse_svg('<g id="x" data-icon="unicorn" data-x="100" data-y="100" data-size="80"/>')
    assert e1.value.id == "unknown_icon"

    with pytest.raises(story.Refusal) as e2:
        parse_svg('<rect id="x" data-icon="database" x="100" y="100" width="80" height="80"/>')
    assert e2.value.id == "wrong_element_kind"

    with pytest.raises(story.Refusal) as e3:
        parse_svg('<defs><g id="x" data-icon="database"/></defs><rect id="r" x="10" y="10" width="20" height="20"/>')
    assert e3.value.id == "disallowed_svg"

    with pytest.raises(story.Refusal) as e4:
        parse_svg('<g id="x" data-icon="database" data-size="0"/>')
    assert e4.value.id == "malformed_number"

    with pytest.raises(story.Refusal) as e5:
        parse_svg('<g id="x" data-icon="database" data-x="nope"/>')
    assert e5.value.id == "malformed_number"

    with pytest.raises(story.Refusal) as e6:
        parse_svg('<g id="x" data-size="80"><rect x="10" y="10" width="40" height="40"/></g>')
    assert e6.value.id == "disallowed_svg"


# 2. Cross-chapter stateful figures: parser, folding, and runtime ---------------------------------


def test_chapter_continuity_parser_rules_and_refusals() -> None:
    plan = story.parse_plan(TWO_CHAPTER_PLAN, 2, {"arch": ARCH_SVG, "summary": SUMMARY_SVG}, text_min=stage.FLOOR)
    ch1 = story.parse_chapter(CH1_TEXT, plan, 1, on_disk=True, text_min=stage.FLOOR)
    assert ch1.continues == ()
    ch1_close = {"arch": figure.closing_state(plan.figures["arch"], ch1)}

    ch2 = story.parse_chapter(CH2_TEXT, plan, 2, on_disk=True, text_min=stage.FLOOR, figure_states=ch1_close)
    assert ch2.continues == ("arch",)

    # Chapter 1 cannot continue a figure from an earlier chapter.
    with pytest.raises(story.Refusal) as e_ch1:
        story.parse_chapter("F arch continue\n" + CH1_TEXT, plan, 1, on_disk=True)
    assert e_ch1.value.id == "misplaced_line"

    # Continuity line must appear at top of chapter, before any B or T line.
    with pytest.raises(story.Refusal) as e_mid:
        story.parse_chapter(CH2_TEXT.replace("F arch continue\n", "") + "\nF arch continue\n", plan, 2, on_disk=True)
    assert e_mid.value.id == "misplaced_line"

    # Malformed F line in chapter is refused.
    with pytest.raises(story.Refusal) as e_form:
        story.parse_chapter(CH2_TEXT.replace("F arch continue", "F arch"), plan, 2, on_disk=True)
    assert e_form.value.id == "no_form"

    # Unknown figure id is refused.
    with pytest.raises(story.Refusal) as e_unk:
        story.parse_chapter(CH2_TEXT.replace("F arch continue", "F ghost continue"), plan, 2, on_disk=True)
    assert e_unk.value.id == "unknown_member"

    # Duplicate continuity line is refused.
    with pytest.raises(story.Refusal) as e_dup:
        story.parse_chapter("F arch continue\n" + CH2_TEXT, plan, 2, on_disk=True)
    assert e_dup.value.id == "duplicate_declaration"

    # Continuing a figure not used in any beat of the chapter is refused.
    with pytest.raises(story.Refusal) as e_unused:
        story.parse_chapter(
            "F summary continue\n"
            + CH2_TEXT.replace("F arch continue\n", "").replace("> summary.look done @full", "> arch.look storage @full"),
            plan,
            2,
            on_disk=True,
        )
    assert e_unused.value.id == "unused_member"


def test_cross_chapter_carry_over_preserves_all_state_dimensions_and_still() -> None:
    plan = story.parse_plan(TWO_CHAPTER_PLAN, 2, {"arch": ARCH_SVG, "summary": SUMMARY_SVG}, text_min=stage.FLOOR)
    ch1 = story.parse_chapter(CH1_TEXT, plan, 1, on_disk=True, text_min=stage.FLOOR)
    ch2 = story.parse_chapter(CH2_TEXT, plan, 2, on_disk=True, text_min=stage.FLOOR)

    carried = figure.carried_states(plan, {1: ch1, 2: ch2})
    assert carried[1] == {}
    assert "arch" in carried[2]
    st_in = carried[2]["arch"]

    # Every closing state property from chapter 1 is captured cleanly (and transient `lit` is cleared).
    assert st_in.shown["gateway"] == 1.0
    assert st_in.shown["auth"] == 1.0
    assert st_in.shown["cache_node"] == 1.0
    assert st_in.shown["job_queue"] == 1.0
    assert st_in.shown["packet"] == 1.0
    assert st_in.shown["worker"] == 0.0
    assert st_in.shown["storage"] == 0.0
    assert st_in.drawn["req_arrow"] == 1.0
    assert st_in.drawn["queue_arrow"] == 1.0
    assert st_in.drawn["worker_arrow"] == 0.0
    assert "client" in st_in.quiet
    assert st_in.tint == {"cache_node": "warn"}
    assert st_in.at == {"packet": "at_queue"}
    assert st_in.text["status"] == "queued: 42"
    assert st_in.lit == ()

    # Stage chapter 2 with carried state and verify frame 0 + closing frame + stage.still().
    look = cast.look(plan)
    spoken2 = [_speak(s) for s in ch2.sentences]
    tl2 = stage.stage(ch2, plan, {}, spoken2, look, text_min=stage.FLOOR, figure_states=carried[2])
    assert isinstance(tl2, pic_figure.Timeline)
    arch_fig = plan.figures["arch"]
    arch_tr = dict(tl2.tracks_of)["arch"]

    mo_start = pic_figure.moment(arch_fig, arch_tr, 0.0)
    assert mo_start.shown["gateway"] == 1.0
    assert mo_start.shown["job_queue"] == 1.0
    assert mo_start.shown["worker"] == 0.0
    assert mo_start.drawn["req_arrow"] == 1.0
    assert mo_start.drawn["queue_arrow"] == 1.0
    assert mo_start.drawn["worker_arrow"] == 0.0
    assert mo_start.level["client"] == pytest.approx(look.quiet)
    assert mo_start.tint["cache_node"][1] == "warn"
    assert mo_start.text["status"][1] == "queued: 42"
    # Packet starts already positioned at `at_queue`, not home!
    m_start = figure.matrices(arch_fig, mo_start.moves)
    pkt_box = figure.box_of(arch_fig, list(arch_fig.parts["packet"].walk()), m_start)
    q_box = figure.box_of(arch_fig, [arch_fig.places["at_queue"]], arch_fig.matrix)
    assert abs((pkt_box[0] + pkt_box[2] / 2) - (q_box[0] + q_box[2] / 2)) < 2.0

    # SVG rendered at chapter 2 sentence 1 still shows carried text and warn tint, and no arch2.svg needed.
    stopped_tl, stopped_i = stage.still(tl2, 0)
    svg_s1 = stage.frame(stopped_tl, {}, stopped_i)
    assert 'data-value="queued: 42"' in svg_s1
    assert look.colours["warn"] in svg_s1

    # By chapter 2 sentence 4 (after move + tint + write), packet is at `at_db`, storage is accent, status is "stored: 42".
    stopped_s4, idx_s4 = stage.still(tl2, 3)
    assert isinstance(stopped_s4, pic_figure.Timeline)
    mo_s4 = pic_figure.moment(arch_fig, dict(stopped_s4.tracks_of)["arch"], idx_s4 / stage.FPS)
    assert mo_s4.tint["storage"][1] == "accent"
    assert mo_s4.tint["cache_node"][1] == "warn"
    assert mo_s4.text["status"][1] == "stored: 42"
    m_s4 = figure.matrices(arch_fig, mo_s4.moves)
    pkt_s4 = figure.box_of(arch_fig, list(arch_fig.parts["packet"].walk()), m_s4)
    db_box = figure.box_of(arch_fig, [arch_fig.places["at_db"]], arch_fig.matrix)
    assert abs((pkt_s4[0] + pkt_s4[2] / 2) - (db_box[0] + db_box[2] / 2)) < 2.0

    # Without `F arch continue`, chapter 2 starts fresh (100% backwards-compatible).
    ch2_fresh = story.parse_chapter(CH2_TEXT.replace("F arch continue\n", ""), plan, 2, on_disk=True, text_min=stage.FLOOR)
    carried_fresh = figure.carried_states(plan, {1: ch1, 2: ch2_fresh})
    assert carried_fresh[2] == {}


def test_parse_chapter_validates_against_carried_state_when_ch1_hid_overlapping_text() -> None:
    svg = """\
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">
  <text id="old_label" x="960" y="540" font-size="56" text-anchor="middle">Step one</text>
  <text id="new_label" data-hidden="" x="960" y="540" font-size="56" text-anchor="middle">Step two</text>
</svg>
"""
    plan_txt = """\
T Swap labels across chapters
R Chapter one hides the old label and chapter two reveals the new label in its place.
X step 1 becomes step 2
L night | crisp
F diag | two labels sharing one spot
F end | closing card
H 1 Hide step one. | | opens: step one | closes: blank
H 2 Show step two. | | opens: blank | closes: step two
"""
    c1 = """\
B Show then hide step one.
S Step one appears and clears out.
> diag.hide old_label @clears
B Hold briefly.
S The spot is now clear for the next chapter.
> end.look done
B Finish beat three.
S Ready to continue.
> hold
"""
    c2 = """\
F diag continue
B Reveal step two in the freed spot.
S Step two takes the empty spot cleanly.
> diag.show new_label @takes
B Hold on step two.
S Nothing overlaps because step one is already hidden.
> diag.look new_label
B Wrap up cleanly.
S That finishes the swap.
> end.look done
"""
    plan = story.parse_plan(plan_txt, 2, {"diag": svg, "end": SUMMARY_SVG}, text_min=stage.FLOOR)
    ch1 = story.parse_chapter(c1, plan, 1, on_disk=True, text_min=stage.FLOOR)
    ch1_close = {"diag": figure.closing_state(plan.figures["diag"], ch1)}

    # With ch1's closing state, ch2 validates cleanly with zero overlap refusal.
    ch2 = story.parse_chapter(c2, plan, 2, on_disk=True, text_min=stage.FLOOR, figure_states=ch1_close)
    assert ch2.continues == ("diag",)

    # Without `F diag continue` (starting fresh), showing new_label over visible old_label IS refused!
    with pytest.raises(story.Refusal) as err:
        story.parse_chapter(c2.replace("F diag continue\n", ""), plan, 2, on_disk=True, text_min=stage.FLOOR)
    assert err.value.id == "unreadable_text"


def test_carried_states_threads_across_intervening_non_figure_chapter() -> None:
    plan_txt = """\
T Three chapter carry
R State persists across an intervening chapter.
X 1 gateway, 2 worker, 3 storage
L night | crisp
F arch | pipeline diagram
F summary | closing card
H 1 Start pipeline. | | opens: browser | closes: gateway
H 2 Interlude chapter. | | opens: summary | closes: summary
H 3 Continue pipeline. | | opens: gateway | closes: storage
"""
    c1 = """\
B Beat one.
S Browser sends to gateway.
> arch.show gateway @gateway
B Beat two.
S Gateway tints accent.
> arch.tint gateway accent @accent
B Beat three.
S Status updates.
> arch.write status (ch1 done) @updates
"""
    c2 = """\
B Interlude one.
S Let us pause on the summary card.
> summary.look done
B Interlude two.
S The pipeline waits offscreen.
> hold
B Interlude three.
S Now back to the pipeline.
> summary.look done
"""
    c3 = """\
F arch continue
B Resume pipeline.
S The worker joins the diagram.
> arch.show worker @worker
B Connect storage.
S Storage appears next.
> arch.show storage @appears
B Wrap up.
S Everything is in place.
> arch.look storage
"""
    plan = story.parse_plan(plan_txt, 3, {"arch": ARCH_SVG, "summary": SUMMARY_SVG}, text_min=stage.FLOOR)
    ch1 = story.parse_chapter(c1, plan, 1, on_disk=True, text_min=stage.FLOOR)
    ch2 = story.parse_chapter(c2, plan, 2, on_disk=True, text_min=stage.FLOOR)
    ch3 = story.parse_chapter(c3, plan, 3, on_disk=True, text_min=stage.FLOOR)
    carried = figure.carried_states(plan, {1: ch1, 2: ch2, 3: ch3})
    assert carried[1] == {}
    assert carried[2] == {}
    assert carried[3]["arch"].shown["gateway"] == 1.0
    assert carried[3]["arch"].tint["gateway"] == "accent"
    assert carried[3]["arch"].text["status"] == "ch1 done"


# 3. Incremental cache soundness and early cutoff -------------------------------------------------


def test_incremental_cache_key_invalidates_ch2_on_ch1_closing_change_and_cuts_off_when_unchanged() -> None:
    plan = story.parse_plan(TWO_CHAPTER_PLAN, 2, {"arch": ARCH_SVG, "summary": SUMMARY_SVG}, text_min=stage.FLOOR)
    look = cast.look(plan)
    ch1 = story.parse_chapter(CH1_TEXT, plan, 1, on_disk=True, text_min=stage.FLOOR)
    ch2 = story.parse_chapter(CH2_TEXT, plan, 2, on_disk=True, text_min=stage.FLOOR)
    spoken1 = [_speak(s) for s in ch1.sentences]
    spoken2 = [_speak(s) for s in ch2.sentences]

    carried_base = figure.carried_states(plan, {1: ch1, 2: ch2})
    k1_base, d1_base = make._pic_input_digests(plan, 1, ch1, {}, spoken1, look, {}, stage.FLOOR, figure_states=carried_base[1])
    k2_base, d2_base = make._pic_input_digests(plan, 2, ch2, {}, spoken2, look, {}, stage.FLOOR, figure_states=carried_base[2])
    assert "carried_figures" not in d1_base
    assert "carried_figures" in d2_base
    assert "icons" in d1_base and "icons" in d2_base

    # (a) Soundness: editing ch1's closing state (tint, write, dim, move, or visibility) MUST change ch2's key!
    mutations = [
        ("tint", CH1_TEXT.replace("> arch.tint cache_node warn @miss", "> arch.tint cache_node accent @miss")),
        ("write", CH1_TEXT.replace("> arch.write status (queued: 42) @waits", "> arch.write status (queued: 99) @waits")),
        ("dim", CH1_TEXT.replace("> arch.quiet client @step", "> arch.quiet gateway @step")),
        ("visibility", CH1_TEXT.replace("> arch.show auth @lock\n> arch.look auth @lock", "> arch.look gateway @lock")),
    ]
    for label, mutated_ch1_text in mutations:
        ch1_mut = story.parse_chapter(mutated_ch1_text, plan, 1, on_disk=True, text_min=stage.FLOOR)
        carried_mut = figure.carried_states(plan, {1: ch1_mut, 2: ch2})
        k2_mut, d2_mut = make._pic_input_digests(plan, 2, ch2, {}, spoken2, look, {}, stage.FLOOR, figure_states=carried_mut[2])
        assert d2_mut["carried_figures"] != d2_base["carried_figures"], f"{label} change failed to bust ch2 carried digest"
        assert folder.key(*k2_mut) != folder.key(*k2_base), f"{label} change failed to bust ch2 frame cache key"

    # (b) Early cutoff: editing ch1 without changing its closing figure state keeps ch2's key IDENTICAL!
    ch1_same_close = story.parse_chapter(
        CH1_TEXT.replace("> arch.look auth @lock", "> arch.look gateway @lock"),
        plan,
        1,
        on_disk=True,
        text_min=stage.FLOOR,
    )
    carried_same = figure.carried_states(plan, {1: ch1_same_close, 2: ch2})
    k2_same, d2_same = make._pic_input_digests(plan, 2, ch2, {}, spoken2, look, {}, stage.FLOOR, figure_states=carried_same[2])
    assert d2_same["carried_figures"] == d2_base["carried_figures"]
    assert folder.key(*k2_same) == folder.key(*k2_base)

    # (c) Precision: editing ch2 leaves ch1's cache key IDENTICAL!
    ch2_mut = story.parse_chapter(
        CH2_TEXT.replace("> arch.write status (stored: 42) @stored", "> arch.write status (committed) @stored"),
        plan,
        2,
        on_disk=True,
        text_min=stage.FLOOR,
    )
    carried_ch2_mut = figure.carried_states(plan, {1: ch1, 2: ch2_mut})
    k1_after, _ = make._pic_input_digests(plan, 1, ch1, {}, spoken1, look, {}, stage.FLOOR, figure_states=carried_ch2_mut[1])
    assert folder.key(*k1_after) == folder.key(*k1_base)


def test_build_render_incremental_invalidation_with_carried_figure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """End-to-end build.render() invalidates ch2 when ch1's closing figure state changes, and keeps ch1 cached when ch2 changes."""
    root = tmp_path / "pipeline_film"
    (root / "cast").mkdir(parents=True)
    (root / "plan.txt").write_text(TWO_CHAPTER_PLAN)
    (root / "floor.txt").write_text("48\n")
    (root / "cast" / "arch.svg").write_text(ARCH_SVG)
    (root / "cast" / "summary.svg").write_text(SUMMARY_SVG)
    (root / "ch1.txt").write_text(CH1_TEXT)
    (root / "ch2.txt").write_text(CH2_TEXT)

    # Stub speech & heavy video encoding while running the REAL build cache, staging, and key computation.
    monkeypatch.setattr(words, "speak", lambda text, ws, cache, **kw: _speak(story.Sentence(text, tuple(ws), (), (), 0)))

    rendered_chapters: list[tuple[int, str]] = []

    def fake_render(tl: stage.Timeline, drawings: dict[str, cast.Drawing], out: Path) -> Path:
        st_tl, st_i = stage.still(tl, 0)
        svg0 = stage.frame(st_tl, drawings, st_i)
        ch_num = 2 if (isinstance(tl, pic_figure.Timeline) and tl.initial_states) else 1
        rendered_chapters.append((ch_num, svg0))
        out.write_bytes(b"fake-mp4")
        return out

    def fake_encode_audio(samples: np.ndarray, out: Path) -> Path:
        out.write_bytes(b"fake-aac")
        return out

    def fake_join(vids: list[Path | list[Path]], auds: list[Path], out: Path) -> Path:
        out.write_bytes(b"fake-joined")
        return out

    monkeypatch.setattr(frames, "render", fake_render)
    monkeypatch.setattr(frames, "encode_audio", fake_encode_audio)
    monkeypatch.setattr(frames, "join", fake_join)

    # 1. Cold build: both chapters render.
    asyncio.run(make.render(root))
    assert {n for n, _ in rendered_chapters} == {1, 2}
    ch2_first_svg = next(svg for n, svg in rendered_chapters if n == 2)
    assert 'data-value="queued: 42"' in ch2_first_svg

    # 2. Clean re-render: zero chapters re-render.
    rendered_chapters.clear()
    asyncio.run(make.render(root))
    assert rendered_chapters == []

    # 3. Edit ch1's closing written status -> BOTH ch1 and ch2 re-render, and ch2's still 0 reflects the new text!
    (root / "ch1.txt").write_text(CH1_TEXT.replace("queued: 42", "queued: 77"))
    rendered_chapters.clear()
    asyncio.run(make.render(root))
    assert {n for n, _ in rendered_chapters} == {1, 2}
    ch2_updated_svg = next(svg for n, svg in rendered_chapters if n == 2)
    assert 'data-value="queued: 77"' in ch2_updated_svg

    # 4. Edit ch2 only -> ONLY ch2 re-renders; ch1 stays cached!
    (root / "ch2.txt").write_text(CH2_TEXT.replace("stored: 42", "stored: 77"))
    rendered_chapters.clear()
    asyncio.run(make.render(root))
    assert [n for n, _ in rendered_chapters] == [2]


# 4. Real film-raster end-to-end demo probe -------------------------------------------------------


def test_two_chapter_icon_architecture_renders_cleanly_with_film_raster(tmp_path: Path) -> None:
    """Render a 2-chapter architecture diagram using standard icons + cross-chapter carry-over via film-raster."""
    if not frames.tool_id("film-raster"):
        pytest.skip("film-raster not available on PATH")

    plan = story.parse_plan(TWO_CHAPTER_PLAN, 2, {"arch": ARCH_SVG, "summary": SUMMARY_SVG}, text_min=stage.FLOOR)
    look = cast.look(plan)
    ch1 = story.parse_chapter(CH1_TEXT, plan, 1, on_disk=True, text_min=stage.FLOOR)
    ch2 = story.parse_chapter(CH2_TEXT, plan, 2, on_disk=True, text_min=stage.FLOOR)
    carried = figure.carried_states(plan, {1: ch1, 2: ch2})

    spoken1 = [_speak(s) for s in ch1.sentences]
    spoken2 = [_speak(s) for s in ch2.sentences]
    tl1 = stage.stage(ch1, plan, {}, spoken1, look, text_min=stage.FLOOR)
    tl2 = stage.stage(ch2, plan, {}, spoken2, look, text_min=stage.FLOOR, figure_states=carried[2])

    out_dir = PROBE_DIR if PROBE_DIR.parent.exists() or Path("/tank/work/scratch").exists() else tmp_path
    out_dir.mkdir(parents=True, exist_ok=True)

    stills = [
        ("ch1_open.png", tl1, 0),
        ("ch1_close.png", tl1, len(ch1.sentences) - 1),
        ("ch2_open.png", tl2, 0),
        ("ch2_close.png", tl2, len(ch2.sentences) - 2),
    ]
    rendered_bytes: dict[str, bytes] = {}
    for fname, tl, sent_idx in stills:
        stopped_tl, frame_idx = stage.still(tl, sent_idx)
        out_path = out_dir / fname
        frames.still(stopped_tl, {}, frame_idx / stage.FPS, out_path)
        assert _png_size(out_path) == (stage.WIDTH, stage.HEIGHT)
        rendered_bytes[fname] = out_path.read_bytes()

    # Each progression step produces distinct pixels.
    assert rendered_bytes["ch1_open.png"] != rendered_bytes["ch1_close.png"]
    assert rendered_bytes["ch1_close.png"] != rendered_bytes["ch2_close.png"]
    assert rendered_bytes["ch2_open.png"] != rendered_bytes["ch2_close.png"]

    # Also rasterize the full 15-icon gallery on both dark (`night`) and light (`paper`) grounds.
    cols = 5
    groups = [
        f'  <g id="ic_{name}" data-icon="{name}" data-x="{140 + (i % cols) * 340}" '
        f'data-y="{140 + (i // cols) * 310}" data-size="96">\n'
        f'    <text x="{140 + (i % cols) * 340 + 48}" y="{140 + (i // cols) * 310 + 156}" '
        f'font-size="48" text-anchor="middle">{name}</text>\n'
        f"  </g>"
        for i, name in enumerate(EXPECTED_ICONS)
    ]
    gallery_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">\n'
        + "\n".join(groups)
        + "\n</svg>\n"
    )
    for theme, look_str in (("night", "night | crisp, technical"), ("paper", "paper | warm, calm")):
        lk = cast.look(story.Plan("Icon Gallery", "R", "1", look_str, {}, {}, ()))
        fig = figure.parse(f"gallery_{theme}", "icon gallery", gallery_svg, lk, text_min=stage.FLOOR)
        out_png = out_dir / f"icons_gallery_{theme}.png"
        pic_figure.whole(fig, lk, out_png)
        assert _png_size(out_png) == (stage.WIDTH, stage.HEIGHT)
