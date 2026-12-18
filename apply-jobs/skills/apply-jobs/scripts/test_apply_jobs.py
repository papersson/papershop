#!/usr/bin/env python3
"""Automated verification suite for the apply-jobs skill scripts and templates.

Runs with `python3 -I` (stdlib only). Checks requiring optional external binaries
(LaTeX / pdftotext) skip cleanly with the install hint when absent (e.g. minimal CI).
"""

from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(SCRIPT_DIR))

import doctor  # noqa: E402
import ledger  # noqa: E402
import render_cv  # noqa: E402


def make_synthetic_avatar(path: Path, size: int = 180) -> None:
    """Create a neutral geometric portrait PNG using Python stdlib only."""
    rows = []
    cx = size / 2.0
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            t = y / size
            r, g, b = int(218 - 28 * t), int(227 - 26 * t), int(235 - 22 * t)
            dx_h, dy_h = x - cx, y - size * 0.40
            if dx_h * dx_h + dy_h * dy_h <= (size * 0.18) ** 2:
                r, g, b = 74, 96, 114
            dx_s, dy_s = (x - cx) / (size * 0.36), (y - size * 0.92) / (size * 0.34)
            if dx_s * dx_s + dy_s * dy_s <= 1.0:
                r, g, b = 36, 58, 77
            row.extend((r, g, b))
        rows.append(bytes(row))

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"".join(rows), 6)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b""))


def build_two_page_senior_cv() -> dict:
    """Synthetic 14-year senior persona to verify clean multi-page flow across all 3 templates."""
    roles = []
    for idx in range(1, 7):
        roles.append(
            {
                "title": f"Principal Operations Lead (Role {idx})",
                "organization": f"Nordic Industrial Systems {idx} AB",
                "dates": f"Jan {2027 - idx * 2} – Dec {2028 - idx * 2}",
                "subtitle": "Göteborg & Copenhagen · Cross-border manufacturing & logistics",
                "bullets": [
                    f"Reduced quarterly supply-chain variance by {18 + idx}% across {40 + idx * 10} European distribution hubs through S&OP redesign.",
                    f"Renegotiated multi-year freight and cold-chain contracts worth {idx}.4M EUR with 99.2% SLA adherence.",
                    f"Led cross-functional reliability, QA, and procurement team of {8 + idx} specialists across Sweden, Denmark, and Germany.",
                    "Delivered audit-ready ISO 9001 and EU GDP compliance documentation with zero major non-conformities.",
                ],
            }
        )
    return {
        "lang": "en",
        "paper_size": "a4",
        "accent_color": "#1F3A4D",
        "density": "balanced",
        "header": {
            "name": "Åsa Lindström",
            "headline": "VP of Operations & Supply Chain Strategy",
            "contact": [
                "asa.lindstrom@example.test",
                "+46 70 123 45 67",
                "Göteborg, Sweden",
                "linkedin.com/in/asa-lindstrom-example",
            ],
        },
        "sections": [
            {
                "title": "Executive Profile",
                "type": "paragraphs",
                "paragraphs": [
                    "Operations executive with fourteen years scaling regulated clinical and industrial supply chains across Northern Europe. Experienced in multi-site S&OP transformation, supplier consolidation, and regulatory inspection readiness."
                ],
            },
            {"title": "Experience", "type": "entries", "entries": roles},
            {
                "title": "Core Competencies",
                "type": "kv",
                "items": [
                    {"label": "Operations", "value": "Global S&OP, cold-chain GDP/GMP, ERP migrations, supplier audits, CAPA"},
                    {"label": "Systems", "value": "SAP S/4HANA, Veeva Vault, Power BI, SQL, Jira"},
                    {"label": "Languages", "value": "Swedish (Native), English (Fluent), German (Working proficiency)"},
                ],
            },
            {
                "title": "Education",
                "type": "entries",
                "entries": [
                    {
                        "title": "M.Sc. in Supply Chain Management",
                        "organization": "School of Business, Economics and Law, University of Gothenburg",
                        "dates": "2010 – 2012",
                    }
                ],
            },
        ],
    }


class TestDoctorAndOS(unittest.TestCase):
    def test_probe_returns_platform_and_harness(self) -> None:
        report = doctor.run_probe()
        self.assertIn(report["system"]["os_family"], ("macos", "windows", "linux", "wsl"))
        self.assertIn("latex", report["system"]["install_hints"])
        self.assertIn("primary", report["harness"])
        self.assertTrue(report["graceful_degradation"]["can_prepare_applications_without_browser"])

    def test_windows_mcp_entry_uses_cmd_wrapper(self) -> None:
        with mock.patch("doctor.platform.system", return_value="Windows"):
            entry = doctor.playwright_mcp_entry()
            self.assertEqual(entry["command"], "cmd")
            self.assertEqual(entry["args"][:2], ["/c", "npx"])
            plat = doctor.detect_platform_info()
            self.assertEqual(plat["os_family"], "windows")
            self.assertEqual(plat["python_command_hint"], "py -3")
            self.assertIn("winget", plat["install_hints"]["latex"])
            self.assertNotIn("brew", plat["install_hints"]["latex"])

    def test_browser_config_dry_run_apply_and_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            with mock.patch("doctor.shutil.which", return_value="/usr/bin/npx"):
                old_cwd = Path.cwd()
                try:
                    os.chdir(cwd)
                    dry = doctor.configure_browser("cursor", scope="project", apply=False)
                    self.assertEqual(dry["status"], "dry_run")
                    self.assertFalse((cwd / ".cursor/mcp.json").exists())

                    applied = doctor.configure_browser("cursor", scope="project", apply=True)
                    self.assertEqual(applied["status"], "configured")
                    self.assertTrue((cwd / ".cursor/mcp.json").is_file())

                    again = doctor.configure_browser("cursor", scope="project", apply=True)
                    self.assertEqual(again["status"], "already_configured")

                    codex = doctor.configure_browser("codex", scope="project", apply=True)
                    self.assertEqual(codex["status"], "configured")
                    self.assertIn("[mcp_servers.playwright]", (cwd / ".codex/config.toml").read_text(encoding="utf-8"))
                    codex_again = doctor.configure_browser("codex", scope="project", apply=True)
                    self.assertEqual(codex_again["status"], "already_configured")
                finally:
                    os.chdir(old_cwd)


class TestCVRendering(unittest.TestCase):
    def test_latex_escaping_and_clickable_contact_hrefs(self) -> None:
        self.assertEqual(render_cv.tex_escape("38% S&OP $1.4M C# a_b"), r"38\% S\&OP \$1.4M C\# a\_b")
        email_tex = render_cv.format_tex_contact_item("asa.lindstrom@example.test")
        self.assertEqual(email_tex, r"\href{mailto:asa.lindstrom@example.test}{asa.lindstrom@example.test}")
        url_tex = render_cv.format_tex_contact_item("https://linkedin.com/in/asa-lindstrom-example")
        self.assertEqual(url_tex, r"\href{https://linkedin.com/in/asa-lindstrom-example}{linkedin.com/in/asa-lindstrom-example}")
        plain_tex = render_cv.format_tex_contact_item("Göteborg, Sweden")
        self.assertEqual(plain_tex, "Göteborg, Sweden")

    def test_latex_source_generation_has_no_unreplaced_tokens(self) -> None:
        data = json.loads((SKILL_ROOT / "templates/cv-data.example.json").read_text(encoding="utf-8"))
        for style in render_cv.LATEX_STYLES:
            tex = render_cv.render_latex_source(style, data, "a4", "balanced", "circle", "portrait.png")
            self.assertNotIn("{{", tex)
            self.assertIn(r"\href{mailto:asa.lindstrom@example.test}", tex)
            self.assertIn(r"\href{https://linkedin.com/in/asa-lindstrom-example}", tex)
            self.assertIn("Åsa Lindström", tex)

    def test_invalid_cv_json_fails_fast(self) -> None:
        with self.assertRaises(ValueError):
            render_cv.parse_cv_data({"header": {"name": ""}, "sections": []})

    def test_compile_all_three_styles_and_two_page_flow(self) -> None:
        engines = [e for e in doctor.find_latex_engines() if e["name"] in ("xelatex", "lualatex", "tectonic")]
        if not engines:
            self.skipTest("No Unicode LaTeX engine (xelatex/lualatex/tectonic) installed on this machine.")

        data_1p = json.loads((SKILL_ROOT / "templates/cv-data.example.json").read_text(encoding="utf-8"))
        data_2p = build_two_page_senior_cv()

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            avatar = tmp_dir / "avatar.png"
            make_synthetic_avatar(avatar)

            # 1-page verification across all 3 styles on primary engine
            for style in render_cv.LATEX_STYLES:
                out_pdf = tmp_dir / f"onepage-{style}.pdf"
                res = render_cv.render_one_style(
                    style=style,
                    data=data_1p,
                    out_pdf=out_pdf,
                    paper_key="a4",
                    density_key="balanced",
                    portrait_style="circle",
                    portrait_path=avatar,
                    engine_pref="latex",
                    latex_bin_pref=engines[0]["name"],
                    preview_png=False,
                )
                self.assertTrue(res["pdf_rendered"])
                if shutil.which("pdftotext"):
                    self.assertEqual(res["inspection"]["ats_text_check"], "passed")
                    self.assertEqual(res["inspection"]["pages"], 1)
                    self.assertEqual(res["inspection"]["warnings"], [])

            # 2-page senior CV verification (especially proves editorial.tex breaks cleanly across pages)
            for style in render_cv.LATEX_STYLES:
                out_pdf = tmp_dir / f"twopage-{style}.pdf"
                res = render_cv.render_one_style(
                    style=style,
                    data=data_2p,
                    out_pdf=out_pdf,
                    paper_key="a4",
                    density_key="balanced",
                    portrait_style="rect",
                    portrait_path=avatar,
                    engine_pref="latex",
                    latex_bin_pref=engines[0]["name"],
                    preview_png=False,
                )
                self.assertTrue(res["pdf_rendered"])
                if shutil.which("pdftotext"):
                    self.assertEqual(res["inspection"]["ats_text_check"], "passed")
                    self.assertEqual(res["inspection"]["pages"], 2, f"{style} should flow cleanly onto 2 pages")


class TestLedgerAndSanitization(unittest.TestCase):
    def test_ledger_lifecycle_idempotency_recall_and_xss(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            ledger_py = str(SCRIPT_DIR / "ledger.py")
            subprocess.check_call([sys.executable, ledger_py, "--workspace", str(ws), "init"], stdout=subprocess.DEVNULL)

            r1 = json.loads(
                subprocess.check_output(
                    [
                        sys.executable,
                        ledger_py,
                        "--workspace",
                        str(ws),
                        "upsert",
                        "--company",
                        "Northwind <script>alert(1)</script>",
                        "--role",
                        "Supply Lead",
                        "--status",
                        "discovered",
                        "--url",
                        "https://jobs.example.test/r/42?utm_source=linkedin",
                        "--probe",
                        "Explain your German GDP audit experience.",
                    ],
                    text=True,
                )
            )
            r2 = json.loads(
                subprocess.check_output(
                    [
                        sys.executable,
                        ledger_py,
                        "--workspace",
                        str(ws),
                        "upsert",
                        "--company",
                        "Northwind <script>alert(1)</script>",
                        "--role",
                        "Supply Lead",
                        "--status",
                        "awaiting_human_submit",
                        "--url",
                        "https://jobs.example.test/r/42",
                        "--cv-file",
                        "cvs/default/CV-editorial.pdf",
                    ],
                    text=True,
                )
            )
            self.assertEqual(r1["action"], "created")
            self.assertEqual(r2["action"], "updated")
            self.assertEqual(r1["id"], r2["id"])

            listed = json.loads(
                subprocess.check_output(
                    [sys.executable, ledger_py, "--workspace", str(ws), "list", "--json"], text=True
                )
            )
            self.assertEqual(len(listed), 1)
            self.assertEqual(len(listed[0]["history"]), 2)

            recall = subprocess.check_output(
                [sys.executable, ledger_py, "--workspace", str(ws), "lookup", "northwind"], text=True
            )
            self.assertIn("CV-editorial.pdf", recall)
            self.assertIn("German GDP audit experience", recall)

            subprocess.check_call(
                [sys.executable, ledger_py, "--workspace", str(ws), "render-review"], stdout=subprocess.DEVNULL
            )
            html_out = (ws / "review.html").read_text(encoding="utf-8")
            self.assertNotIn("<script>alert(1)</script>", html_out)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html_out)

    def test_zero_pycache_inside_skill_tree(self) -> None:
        for p in SKILL_ROOT.rglob("*"):
            self.assertNotIn("__pycache__", p.parts, f"Bytecode leaked into skill tree: {p}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
