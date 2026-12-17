"""Tests for lightweight `film status [ROOT...]` scanner, classifier, table/JSON/HTML views."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from film import basis, status
from film.make import cli


def _write_mp4(path: Path, payload: bytes = b"fake-mp4-bytes") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


def _make_premise(film_dir: Path, subject: str = "How a B-tree index works") -> None:
    film_dir.mkdir(parents=True, exist_ok=True)
    (film_dir / "premise.md").write_text(
        f"# Premise card\n\nSubject: {subject}\nAudience: Developers\nLength: 2 minutes\n"
        "Takeaway: Sorted keys reduce page reads.\nKeep: nothing\nNotes: none\n",
        encoding="utf-8",
    )


def _make_sketches(film_dir: Path, slots: tuple[str, ...] = ("a", "b", "c")) -> None:
    blocks = []
    for s in slots:
        mp4 = _write_mp4(film_dir / f"sketch-{s}" / "film" / "film.mp4")
        blocks.append(f"## Sketch {s}\n- Spine: Spine {s}\n- Family: claude\n- Film: {mp4}\n- Length: 45.0 s\n")
    (film_dir / "sketches.md").write_text("# Sketches\n\n" + "\n".join(blocks), encoding="utf-8")


def _make_director_ready(
    film_dir: Path,
    *,
    subject: str = "Mark and sweep GC",
    teachback_status: str = "pass",
    gaps: tuple[str, ...] = (),
) -> Path:
    _make_premise(film_dir, subject=subject)
    _make_sketches(film_dir, ("a", "b"))
    (film_dir / "pick.md").write_text("Pick: a\nNote: none\nTime: 2026-12-12T10:00:00Z\n", encoding="utf-8")
    final_dir = film_dir / "final"
    final_dir.mkdir(parents=True, exist_ok=True)
    r1 = _write_mp4(final_dir / "round1" / "film" / "film.mp4")
    r2 = _write_mp4(final_dir / "round2" / "film" / "film.mp4")
    (final_dir / "rounds.md").write_text(
        "# Rounds\n\n"
        "| Round | Whose notes | Notes | Cut length | Time (UTC) |\n"
        "|---|---|---|---|---|\n"
        "| 1 | director | 3 | 120.0 s | 2026-12-12T10:10:00Z |\n"
        "| 2 | director | 0 | 118.4 s | 2026-12-12T10:20:00Z |\n",
        encoding="utf-8",
    )
    (final_dir / "final.txt").write_text(f"{r2.resolve()}\n", encoding="utf-8")
    gap_lines = "".join(f"GAP: {g}\n" for g in gaps)
    (final_dir / "teach-back.md").write_text(
        f"# Teach-back\nFilm: {r2.resolve()}\nStatus: {teachback_status}\n\n"
        f"## Premise takeaway\nReachability from roots keeps objects alive.\n\n"
        f"## Retelling\nThe collector walks references from roots.\n{gap_lines}",
        encoding="utf-8",
    )
    assert r1.exists()
    return r2


def test_classifies_all_six_states(tmp_path: Path) -> None:
    # 1. sketching
    d_sketch = tmp_path / "01-sketching"
    _make_premise(d_sketch, subject="DNS resolution")

    # 2. waiting_for_pick
    d_pick = tmp_path / "02-waiting-pick"
    _make_premise(d_pick, subject="TLS handshake")
    _make_sketches(d_pick, ("a", "b", "c"))

    # 3. directing
    d_dir = tmp_path / "03-directing"
    _make_premise(d_dir, subject="Database index")
    _make_sketches(d_dir, ("a",))
    (d_dir / "pick.md").write_text("Pick: a\n", encoding="utf-8")
    (d_dir / "final").mkdir()
    _write_mp4(d_dir / "final" / "round1" / "film" / "film.mp4")
    (d_dir / "final" / "rounds.md").write_text(
        "# Rounds\n\n| Round | Whose notes | Notes | Cut length | Time (UTC) |\n"
        "|---|---|---|---|---|\n"
        "| 1 | director | 4 | 130.0 s | 2026-12-12T09:00:00Z |\n",
        encoding="utf-8",
    )

    # 4. ready
    d_ready = tmp_path / "04-ready"
    _make_director_ready(d_ready, subject="Mark and sweep GC", teachback_status="pass")

    # 5. needs_notes (grounded teach-back gap)
    d_gap = tmp_path / "05-needs-notes-gap"
    _make_director_ready(
        d_gap,
        subject="Cycle collection",
        teachback_status="gap",
        gaps=("Never showed two dead objects pointing only at each other",),
    )

    # 5b. needs_notes (open human notes in his-notes.json)
    d_open = tmp_path / "06-needs-notes-open"
    _make_director_ready(d_open, subject="TCP congestion", teachback_status="pass")
    (d_open / "final" / "his-notes.json").write_text(
        json.dumps(
            {
                "schema": 1,
                "notes": [
                    {"id": "n1", "status": "open", "intent": "fix", "text": "Slow down the diagram"},
                    {"id": "n2", "status": "done", "intent": "fix", "text": "Fixed"},
                    {"id": "r1", "type": "round", "status": "open"},
                    {"id": "a1", "intent": "director_audit", "status": "open"},
                ],
            }
        ),
        encoding="utf-8",
    )

    # 6. failed (final.txt pointing to missing mp4)
    d_fail = tmp_path / "07-failed"
    _make_director_ready(d_fail, subject="Broken export", teachback_status="pass")
    (d_fail / "final" / "final.txt").write_text("/nonexistent/round9/film/film.mp4\n", encoding="utf-8")

    report = status.scan_status([tmp_path], now=datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc))
    by_name = {f.name: f for f in report.films}

    assert by_name["01-sketching"].state == "sketching"
    assert by_name["02-waiting-pick"].state == "waiting_for_pick"
    assert by_name["02-waiting-pick"].cut_count == 3
    assert by_name["03-directing"].state == "directing"
    assert by_name["03-directing"].round_count == 1
    assert by_name["03-directing"].cut_count == 2
    assert by_name["04-ready"].state == "ready"
    assert by_name["04-ready"].teachback_status == "pass"
    assert by_name["04-ready"].round_count == 2
    assert by_name["04-ready"].cut_count == 4
    assert by_name["05-needs-notes-gap"].state == "needs_notes"
    assert by_name["05-needs-notes-gap"].teachback_status == "gap"
    assert by_name["05-needs-notes-gap"].teachback_gaps == (
        "Never showed two dead objects pointing only at each other",
    )
    assert by_name["06-needs-notes-open"].state == "needs_notes"
    assert by_name["06-needs-notes-open"].open_notes == 1
    assert by_name["06-needs-notes-open"].total_notes == 2
    assert by_name["07-failed"].state == "failed"

    # Ordering: failed -> waiting_for_pick -> needs_notes -> directing -> sketching -> ready
    ordered_states = [f.state for f in report.films]
    assert ordered_states[0] == "failed"
    assert ordered_states[1] == "waiting_for_pick"
    assert ordered_states[-1] == "ready"


def test_standalone_make_states_and_attempts_warnings(tmp_path: Path) -> None:
    # Standalone ready film with chapters + basis linkage
    b_dir = tmp_path / "basis"
    b_dir.mkdir()
    f_ok = tmp_path / "standalone-ok"
    f_ok.mkdir()
    (f_ok / "plan.txt").write_text("T Standalone Explainer\n", encoding="utf-8")
    _write_mp4(f_ok / "film.mp4")
    _write_mp4(f_ok / "ch1.mp4")
    _write_mp4(f_ok / "ch2.mp4")
    basis.attach_basis(f_ok, b_dir)

    # Standalone with review/index.html -> needs_notes
    f_rev = tmp_path / "standalone-review"
    f_rev.mkdir()
    (f_rev / "plan.txt").write_text("T Git Snapshots\n", encoding="utf-8")
    _write_mp4(f_rev / "film.mp4")
    (f_rev / "review").mkdir()
    (f_rev / "review" / "index.html").write_text("<html></html>", encoding="utf-8")
    _write_mp4(f_rev / "review" / "cut-1.mp4")

    # Standalone failed (all attempts refused, plus malformed line surfaced as warning)
    f_refused = tmp_path / "standalone-refused"
    f_refused.mkdir()
    (f_refused / "plan.txt").write_text("T Broken Plan\n", encoding="utf-8")
    (f_refused / "attempts.jsonl").write_text(
        '{"accepted": false, "chapter": 1}\n'
        '{"accepted": false, "chapter": 1}\n'
        "not-json-line\n",
        encoding="utf-8",
    )

    # Standalone with corrupt his-notes.json -> warning surfaced, does not crash
    f_corrupt = tmp_path / "standalone-corrupt-notes"
    f_corrupt.mkdir()
    (f_corrupt / "plan.txt").write_text("T Corrupt Notes\n", encoding="utf-8")
    _write_mp4(f_corrupt / "film.mp4")
    (f_corrupt / "final").mkdir()
    (f_corrupt / "final" / "his-notes.json").write_text("{broken", encoding="utf-8")

    st_ok = status.inspect_film_dir(f_ok)
    assert st_ok.state == "ready"
    assert st_ok.title == "Standalone Explainer"
    assert len(st_ok.clips) == 2
    assert st_ok.basis_path == str(b_dir.resolve())
    assert st_ok.basis_digest is not None

    st_rev = status.inspect_film_dir(f_rev)
    assert st_rev.state == "needs_notes"
    assert st_rev.review_page == (f_rev / "review" / "index.html").resolve()
    assert st_rev.cut_count == 1

    st_ref = status.inspect_film_dir(f_refused)
    assert st_ref.state == "failed"
    assert st_ref.attempt_count == 2
    assert st_ref.refused_attempts == 2
    assert any("attempts.jsonl line 3" in w for w in st_ref.warnings)

    st_cor = status.inspect_film_dir(f_corrupt)
    assert any("his-notes.json" in w for w in st_cor.warnings)


def test_discovery_prunes_internal_film_subdirs_and_deduplicates(tmp_path: Path) -> None:
    proj = tmp_path / "gc-film"
    _make_director_ready(proj)
    # Internal working folders that also hold premise.md or film.mp4 must NOT be listed separately!
    (proj / "judging").mkdir()
    (proj / "judging" / "premise.md").write_text("Subject: Duplicate\n", encoding="utf-8")
    (proj / "spines-work").mkdir()
    (proj / "spines-work" / "premise.md").write_text("Subject: Duplicate 2\n", encoding="utf-8")
    _write_mp4(proj / "final" / "teach-back" / "film.mp4")

    # Non-film folder ignored
    (tmp_path / "random-logs").mkdir()
    (tmp_path / "random-logs" / "run.log").write_text("ok\n", encoding="utf-8")

    found = status.discover_films([tmp_path, proj])
    assert [p.resolve() for p in found] == [proj.resolve()]


def test_table_json_and_xss_safe_html_outputs(tmp_path: Path) -> None:
    proj = tmp_path / "xss-film"
    _make_director_ready(
        proj,
        subject='<script>alert("xss")</script> & Memory',
        teachback_status="gap",
        gaps=('Missing <img src=x onerror=alert(1)>',),
    )
    (proj / "review").mkdir()
    (proj / "review" / "index.html").write_text("<html></html>", encoding="utf-8")

    report = status.scan_status([tmp_path], now=datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc))

    table = status.format_table(report)
    assert "FILM" in table and "TEACH-BACK" in table
    assert "xss-film" in table
    assert "needs_notes" in table
    assert "gap" in table
    assert "1 film: 1 needs_notes" in table

    payload = json.loads(status.format_json(report))
    assert payload["schema"] == 1
    assert payload["total"] == 1
    assert payload["films"][0]["teachback_status"] == "gap"

    out_html = tmp_path / "dash" / "index.html"
    status.write_html(report, out_html)
    html_text = out_html.read_text(encoding="utf-8")
    assert 'name="viewport" content="width=device-width, initial-scale=1"' in html_text
    assert '<script>alert("xss")</script>' not in html_text
    assert '&lt;script&gt;alert("xss")&lt;/script&gt; &amp; Memory' in html_text
    assert "&lt;img src=x onerror=alert(1)&gt;" in html_text
    assert "Watch MP4" in html_text
    assert "Open review" in html_text
    assert "teach-back: gap" in html_text


def test_cli_entrypoints_status(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    proj = tmp_path / "ep1"
    _make_director_ready(proj)
    html_out = tmp_path / "out.html"

    # Direct module entry point (`bin/film status`)
    code = status.main(["status", str(tmp_path), "--json", "--html", str(html_out)])
    assert code == 0
    assert html_out.is_file()
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["total"] == 1
    assert parsed["films"][0]["state"] == "ready"

    # Nonexistent path returns exit code 2
    code_bad = status.main([str(tmp_path / "missing")])
    assert code_bad == 2
    assert "path not found" in capsys.readouterr().err

    # `python -m film.make status` entry point
    with pytest.raises(SystemExit) as exc:
        cli.main(["status", str(tmp_path), "--state", "ready"])
    assert exc.value.code == 0
    assert "ep1" in capsys.readouterr().out
