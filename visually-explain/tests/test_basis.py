"""Tests for declarative `--basis DIR` overlay (`film/basis.py`, `session.py`, `cli.py`)."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path

import pytest

from film import basis, story, words
from film.folder import Folder
from film.make import cli, session

_SIMPLE_DRAWING = """\
rect 20 20 160 158 r6 f=accent2
label 36 28 128 32
part inner_wall pivot 100 122
 rect 34 74 132 94 r3 f=paper
end
pose closed
pose warming | inner_wall f=accent
"""

_LOCAL_DRAWING = """\
rect 20 20 160 158 r6 f=accent
label 36 28 128 32
part inner_wall pivot 100 122
 rect 34 74 132 94 r3 f=paper
end
pose closed
pose warming | inner_wall f=accent2
"""

_SIMPLE_SVG = """\
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200">
  <g id="node_a"><rect x="10" y="10" width="120" height="60" fill="#ffffff" stroke="#111111"/><text x="70" y="46" font-size="24">Node A</text></g>
</svg>
"""

_LOCAL_SVG = """\
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200">
  <g id="node_a"><rect x="10" y="10" width="140" height="60" fill="#ddeeff" stroke="#111111"/><text x="80" y="46" font-size="24">Local A</text></g>
</svg>
"""

_MINIMAL_PLAN = """\
T How does a shared box store heat?
R A cold box at 4 °C absorbs heat from a shared coil until it reaches 22 °C.
X Box starts at 4 °C and kitchen is 22 °C, a difference of 18 °C.
L cool, brushed steel
C box | the cold box at 4 °C | inner_wall | closed, warming | medium
C shared | the shared coil carrying heat | inner_wall | closed, warming | small
H 1 Kokoro shows the 4 °C box warming toward 22 °C beside the shared coil. | box, shared | opens: closed box at 4 °C | closes: warming box at 22 °C
"""

_MINIMAL_CH1 = """\
B Kokoro shows the cold box.
S Kokoro draws the *box* at 4 degrees.
> box.closed (4 °C)

B Heat enters through the shared coil.
S Heat moves through the *shared* coil toward 22 degrees.
> shared.warming (22 °C)

B The box warms up to kitchen temperature.
S The box reaches 22 degrees and stops warming.
> box.warming (22 °C)
"""


def _make_basis(root: Path) -> Path:
    b = root / "series-basis"
    (b / "cast").mkdir(parents=True)
    (b / "cast" / "box.txt").write_text(_SIMPLE_DRAWING, encoding="utf-8")
    (b / "cast" / "shared.txt").write_text(_SIMPLE_DRAWING.replace("160 158", "140 140"), encoding="utf-8")
    (b / "cast" / "arch.svg").write_text(_SIMPLE_SVG, encoding="utf-8")
    (b / "pronunciations.txt").write_text(
        "# Shared series phoneme overrides\n"
        "Kokoro: koʊˈkɔɹoʊ\n"
        '{"word": "NixOS", "sounds": "nɪks oʊ ɛs"}\n',
        encoding="utf-8",
    )
    (b / "terms.txt").write_text(
        "# Standing names\n"
        "Heap: memory region for dynamically allocated objects\n"
        "Root = stack variable reachable directly by code\n"
        "Sweeper\n",
        encoding="utf-8",
    )
    return b


def test_load_empty_basis_dir(tmp_path: Path) -> None:
    empty = tmp_path / "empty-basis"
    empty.mkdir()
    assets = basis.load_basis_dir(empty)
    assert assets.cast_drawings == ()
    assert assets.cast_figures == ()
    assert assets.pronunciations.is_empty()
    assert assets.terms == ()
    assert len(assets.raw_digest) == 32


def test_load_and_parse_basis_assets(tmp_path: Path) -> None:
    b = _make_basis(tmp_path)
    assets = basis.load_basis_dir(b)
    assert dict(assets.cast_drawings) == {
        "box": _SIMPLE_DRAWING,
        "shared": _SIMPLE_DRAWING.replace("160 158", "140 140"),
    }
    assert dict(assets.cast_figures) == {"arch": _SIMPLE_SVG}
    assert assets.pronunciations.word_map() == {
        "Kokoro": "koʊˈkɔɹoʊ",
        "NixOS": "nɪks oʊ ɛs",
    }
    assert [t.term for t in assets.terms] == ["Heap", "Root", "Sweeper"]
    writer_block = basis.format_terms_for_writers(assets.terms)
    assert "- Heap: memory region for dynamically allocated objects" in writer_block
    assert "- Sweeper" in writer_block


def test_parse_pronunciations_rejects_invalid_and_duplicates() -> None:
    with pytest.raises(basis.BasisError, match="Kokoro phonemes"):
        basis.parse_pronunciations("Kokoro: !!!invalid!!!")
    with pytest.raises(basis.BasisError, match="duplicate"):
        basis.parse_pronunciations("Kokoro: koʊˈkɔɹoʊ\nKokoro: koʊˈkɔɹoʊ\n")
    with pytest.raises(basis.BasisError, match="invalid JSON"):
        basis.parse_pronunciations("{bad json}\n")
    with pytest.raises(basis.BasisError, match="JSON pronunciation must have keys"):
        basis.parse_pronunciations('{"word": "Kokoro", "sounds": "koʊˈkɔɹoʊ", "extra": 1}\n')


def test_basis_rejects_symlink_escape_and_bad_cast_name(tmp_path: Path) -> None:
    outside = tmp_path / "secret.txt"
    outside.write_text("secret", encoding="utf-8")
    b = tmp_path / "basis"
    (b / "cast").mkdir(parents=True)
    os.symlink(outside, b / "cast" / "escape.txt")
    with pytest.raises(basis.BasisError, match="escapes basis directory"):
        basis.load_basis_dir(b)

    b2 = tmp_path / "basis2"
    (b2 / "cast").mkdir(parents=True)
    (b2 / "cast" / "bad name.txt").write_text(_SIMPLE_DRAWING, encoding="utf-8")
    with pytest.raises(basis.BasisError, match="invalid basis cast identifier"):
        basis.load_basis_dir(b2)


def test_local_files_always_win_over_basis(tmp_path: Path) -> None:
    b = _make_basis(tmp_path)
    film_dir = tmp_path / "ep1"
    (film_dir / "cast").mkdir(parents=True)
    (film_dir / "cast" / "box.txt").write_text(_LOCAL_DRAWING, encoding="utf-8")
    (film_dir / "cast" / "arch.svg").write_text(_LOCAL_SVG, encoding="utf-8")
    (film_dir / "pronunciations.txt").write_text("Kokoro: kəˈkɔɹoʊ\n", encoding="utf-8")
    (film_dir / "terms.txt").write_text("heap: episode-specific heap\nStack: call frames\n", encoding="utf-8")

    resolved = basis.attach_basis(film_dir, b)
    assert resolved.source == "live"
    assert "box" not in resolved.drawing_map()
    assert "shared" in resolved.drawing_map()
    assert "arch" not in resolved.figure_map()

    eff_box = basis.effective_cast_drawing(film_dir, "box", resolved)
    assert eff_box == (_LOCAL_DRAWING, "local")
    eff_shared = basis.effective_cast_drawing(film_dir, "shared", resolved)
    assert eff_shared == (_SIMPLE_DRAWING.replace("160 158", "140 140"), "basis")

    eff_figs = basis.effective_cast_figures(film_dir, resolved)
    assert eff_figs["arch"] == (_LOCAL_SVG, "local")

    # Local word override wins over basis word override; non-overridden basis word survives.
    assert resolved.pronunciations.word_map() == {
        "Kokoro": "kəˈkɔɹoʊ",
        "NixOS": "nɪks oʊ ɛs",
    }
    assert resolved.basis_pronunciations.word_map() == {"NixOS": "nɪks oʊ ɛs"}

    # Local term overrides basis term case-insensitively while inheriting non-overridden basis terms.
    terms_by_key = {t.key: t for t in resolved.terms}
    assert terms_by_key["heap"].note == "episode-specific heap"
    assert terms_by_key["heap"].origin == "local"
    assert terms_by_key["root"].origin == "basis"
    assert terms_by_key["stack"].origin == "local"

    assert "cast/box.txt" in resolved.overridden_locally
    assert "cast/arch.svg" in resolved.overridden_locally
    assert "pronunciation:word:Kokoro" in resolved.overridden_locally
    assert "term:heap" in resolved.overridden_locally


def test_occurrence_override_beats_word_override_for_same_sentence(tmp_path: Path) -> None:
    b = tmp_path / "basis"
    b.mkdir()
    sent = "Kokoro reads Kokoro cleanly."
    (b / "pronunciations.txt").write_text("Kokoro: koʊˈkɔɹoʊ\n", encoding="utf-8")

    film_dir = tmp_path / "ep"
    film_dir.mkdir()
    local_occ = {
        "chapter": 1,
        "sentence": 1,
        "text": sent,
        "offset": 0,
        "word": "Kokoro",
        "sounds": "kəˈkɔɹoʊ",
    }
    (film_dir / "pronunciations.txt").write_text(json.dumps(local_occ) + "\n", encoding="utf-8")

    resolved = basis.attach_basis(film_dir, b)
    per_sentence = resolved.pronunciations.resolve_for_sentence(1, 1, sent)
    by_offset = {occ.offset: ps for occ, ps in per_sentence.items()}
    assert by_offset == {0: "kəˈkɔɹoʊ", 13: "koʊˈkɔɹoʊ"}


def test_editing_basis_invalidates_only_dependent_episodes(tmp_path: Path) -> None:
    b = _make_basis(tmp_path)
    ep_dependent = tmp_path / "ep1"
    ep_overridden = tmp_path / "ep2"
    ep_dependent.mkdir()
    (ep_overridden / "cast").mkdir(parents=True)
    (ep_overridden / "cast" / "box.txt").write_text(_LOCAL_DRAWING, encoding="utf-8")
    (ep_overridden / "pronunciations.txt").write_text("Kokoro: kəˈkɔɹoʊ\n", encoding="utf-8")

    r1_before = basis.attach_basis(ep_dependent, b)
    r2_before = basis.attach_basis(ep_overridden, b)

    # Edit basis/cast/box.txt: ep1 depends on it, ep2 shadows it locally -> early cutoff on ep2!
    (b / "cast" / "box.txt").write_text(_SIMPLE_DRAWING.replace("160 158", "164 158"), encoding="utf-8")
    r1_after_box = basis.load_for_film(ep_dependent, refresh_snapshot=True)
    r2_after_box = basis.load_for_film(ep_overridden, refresh_snapshot=True)
    assert r1_after_box is not None and r2_after_box is not None
    assert r1_after_box.digest != r1_before.digest
    assert r2_after_box.digest == r2_before.digest

    # Edit basis pronunciation for Kokoro: ep1 depends on it, ep2 shadows it locally.
    (b / "pronunciations.txt").write_text(
        "Kokoro: koʊkəˈɹoʊ\n"
        '{"word": "NixOS", "sounds": "nɪks oʊ ɛs"}\n',
        encoding="utf-8",
    )
    r1_after_pron = basis.load_for_film(ep_dependent, refresh_snapshot=True)
    r2_after_pron = basis.load_for_film(ep_overridden, refresh_snapshot=True)
    assert r1_after_pron is not None and r2_after_pron is not None
    assert r1_after_pron.digest != r1_after_box.digest
    assert r2_after_pron.digest == r2_after_box.digest

    # Edit basis/cast/shared.txt: BOTH episodes inherit it -> both digests change!
    (b / "cast" / "shared.txt").write_text(_SIMPLE_DRAWING.replace("160 158", "130 130"), encoding="utf-8")
    r1_after_shared = basis.load_for_film(ep_dependent, refresh_snapshot=True)
    r2_after_shared = basis.load_for_film(ep_overridden, refresh_snapshot=True)
    assert r1_after_shared is not None and r2_after_shared is not None
    assert r1_after_shared.digest != r1_after_pron.digest
    assert r2_after_shared.digest != r2_after_pron.digest


def test_moved_film_reproduces_from_snapshot_with_warning_and_verifies_checksum(tmp_path: Path) -> None:
    b = _make_basis(tmp_path)
    film_dir = tmp_path / "ep-orig"
    film_dir.mkdir()
    live = basis.attach_basis(film_dir, b)

    # Snapshot write is idempotent.
    manifest_before = (film_dir / basis.SNAPSHOT_DIR / basis.MANIFEST_FILE).read_bytes()
    basis.write_snapshot(film_dir, live)
    assert (film_dir / basis.SNAPSHOT_DIR / basis.MANIFEST_FILE).read_bytes() == manifest_before

    # Move the film folder and delete the original basis folder.
    moved = tmp_path / "elsewhere" / "ep-moved"
    moved.parent.mkdir()
    shutil.move(str(film_dir), str(moved))
    shutil.rmtree(b)

    reproduced = basis.load_for_film(moved)
    assert reproduced is not None
    assert reproduced.source == "snapshot"
    assert reproduced.warning is not None
    assert ".basis_snapshot" in reproduced.warning
    assert reproduced.digest == live.digest
    assert reproduced.drawing_map() == live.drawing_map()
    assert reproduced.figure_map() == live.figure_map()
    assert reproduced.pronunciations == live.pronunciations
    assert [t.key for t in reproduced.terms] == [t.key for t in live.terms]

    # Tampering with a snapshotted file fails checksum verification loudly.
    (moved / basis.SNAPSHOT_DIR / "cast" / "box.txt").write_text("tampered\n", encoding="utf-8")
    with pytest.raises(basis.BasisError, match="checksum verification"):
        basis.load_for_film(moved)


def test_relative_basis_marker_works_when_series_moves_together(tmp_path: Path) -> None:
    series = tmp_path / "series-v1"
    b = _make_basis(series)
    ep = series / "ep1"
    ep.mkdir()
    (ep / basis.BASIS_FILE).write_text("../series-basis\n", encoding="utf-8")

    loaded = basis.load_for_film(ep, refresh_snapshot=True)
    assert loaded is not None
    assert loaded.source == "live"
    assert loaded.resolved_dir == b.resolve()

    moved_series = tmp_path / "series-v2"
    shutil.move(str(series), str(moved_series))
    loaded_moved = basis.load_for_film(moved_series / "ep1")
    assert loaded_moved is not None
    assert loaded_moved.source == "live"
    assert loaded_moved.resolved_dir == (moved_series / "series-basis").resolve()


def test_missing_explicit_basis_fails_fast(tmp_path: Path) -> None:
    film_dir = tmp_path / "ep"
    film_dir.mkdir()
    missing = tmp_path / "does-not-exist"
    with pytest.raises(basis.BasisError, match="basis directory not found"):
        basis.attach_basis(film_dir, missing)
    with pytest.raises(basis.BasisError, match="basis directory not found"):
        basis.load_for_film(film_dir, explicit_basis=missing)


def test_session_from_disk_and_speaker_use_basis_and_snapshot(tmp_path: Path) -> None:
    b = _make_basis(tmp_path)
    film_dir = tmp_path / "ep-render"
    film_dir.mkdir()
    (film_dir / "plan.txt").write_text(_MINIMAL_PLAN, encoding="utf-8")
    (film_dir / "ch1.txt").write_text(_MINIMAL_CH1, encoding="utf-8")
    basis.attach_basis(film_dir, b)

    # from_disk resolves cast/box.txt from basis (and compiles it!) without a local cast/box.txt file.
    f = Folder(film_dir)
    plan, chapters, drawn = session.from_disk(f, compile_drawings=True)
    assert "box" in plan.cast
    assert drawn["box"] == _SIMPLE_DRAWING
    assert not (film_dir / "cast" / "box.txt").exists()

    # Speaker resolves basis word pronunciation into .cache/basis_pronunciations without polluting film root.
    speaker = session.Speaker(f)
    ch1 = chapters[1][0]
    pairs = speaker.pairs(ch1)
    assert pairs == [
        ("Kokoro draws the box at 4 degrees.", (1, 1)),
        ("Heat moves through the shared coil toward 22 degrees.", None),
        ("The box reaches 22 degrees and stops warming.", None),
    ]
    assert not (film_dir / words.PRONUNCIATIONS).exists()
    overlay_pron = f.cache / "basis_pronunciations" / words.PRONUNCIATIONS
    assert overlay_pron.is_file()
    marked = words.local_text(
        "Kokoro draws the box at 4 degrees.",
        f.cache / "voice",
        local_cache=f.cache / "basis_pronunciations" / words.LOCAL_CACHE,
        position=(1, 1),
    )
    assert marked == "[Kokoro](/koʊˈkɔɹoʊ/) draws the box at 4 degrees."

    # Film.draw + Film.cast_of compiles basis drawing without writing a local override file.
    async def _check_film_draw() -> None:
        film_obj = session.Film(film_dir)
        try:
            film_obj.plan = plan
            film_obj.draw(plan.cast["box"], plan)
            got = await film_obj.cast_of(["box"])
            assert got["box"][0] == _SIMPLE_DRAWING
            assert not (film_dir / "cast" / "box.txt").exists()
        finally:
            film_obj.close()

    asyncio.run(_check_film_draw())

    # After deleting live basis, from_disk still reproduces cleanly from .basis_snapshot/.
    shutil.rmtree(b)
    _, _, drawn_snap = session.from_disk(f, compile_drawings=False)
    assert drawn_snap["box"] == _SIMPLE_DRAWING


def test_cli_basis_flag_validation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    film_dir = tmp_path / "film"
    film_dir.mkdir()
    missing_basis = tmp_path / "no-such-basis"
    codes: list[int] = []

    def fake_leave(code: int) -> None:
        codes.append(code)
        raise SystemExit(code)

    monkeypatch.setattr(cli, "_leave", fake_leave)
    with pytest.raises(SystemExit) as exc:
        cli.main(["render", str(film_dir), "--basis", str(missing_basis)])
    assert exc.value.code == 1
    assert codes == [1]
    err = capsys.readouterr().err
    assert "basis directory not found" in err
