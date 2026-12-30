#!/usr/bin/env python3
"""Tests for check_ui.py. Browser checks skip cleanly with the fix named if no Chromium/Chrome is installed."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_ui

GOOD_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sensor calibration</title>
<style>
  :root { color-scheme: light dark; }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    padding: 16px;
    background: Canvas;
    color: CanvasText;
    font: 15px/1.5 -apple-system, BlinkMacSystemFont, system-ui, sans-serif;
  }
  main { max-width: 680px; margin: 0 auto; }
  h1 { font-size: 20px; line-height: 1.25; margin: 0 0 8px; }
  p { margin: 0 0 14px; }
  .panel {
    border-radius: 12px;
    padding: 12px;
    box-shadow: 0 0 0 1px color-mix(in oklab, CanvasText 12%, transparent);
  }
  .controls { display: flex; gap: 8px; align-items: center; margin-top: 12px; flex-wrap: wrap; }
  button {
    font: inherit;
    font-size: 14px;
    min-height: 36px;
    padding: 0 14px;
    border-radius: 8px;
    border: 0;
    background: CanvasText;
    color: Canvas;
    cursor: pointer;
  }
  input[type="text"] {
    font: inherit;
    font-size: 14px;
    min-height: 36px;
    padding: 0 10px;
    border-radius: 8px;
    border: 1px solid color-mix(in oklab, CanvasText 25%, transparent);
    background: Canvas;
    color: CanvasText;
  }
  .drawer[hidden] { display: none !important; }
  @media (pointer: coarse) {
    button, input[type="text"] { min-height: 44px; font-size: 16px; }
  }
</style>
</head>
<body>
<main>
  <h1>Zero pressure offset before logging?</h1>
  <p>Zeroing removes the +1.4 hPa drift measured at sea level across all 12 buoys.</p>
  <div class="panel" id="reading">Current offset: <strong id="val">+1.4 hPa</strong></div>
  <div class="controls">
    <label for="note">Operator tag</label>
    <input id="note" type="text" value="dock-check">
    <button type="button" id="apply">Apply zero offset</button>
  </div>
  <div class="drawer" id="drawer" hidden><button type="button" id="inner">Hidden action</button></div>
</main>
<script>
  document.getElementById('apply').addEventListener('click', () => {
    document.getElementById('val').textContent = '0.0 hPa';
  });
</script>
</body>
</html>
"""


SLOP_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Broken generated dashboard</title>
<style>
  body { margin: 0; padding: 16px; background: #ffffff; color: #111111; font-family: system-ui, sans-serif; }
  .eyebrow { font-size: 11px; text-transform: uppercase; color: #6366f1; }
  .trunc {
    width: 160px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .invisible-btn { background: var(--undefined-token, transparent); color: #ffffff; border: 0; padding: 8px; }
  .broken-hidden { display: inline-flex; }
  .trap { opacity: 0; pointer-events: none; }
  textarea { font-size: 13px; }
  input { font-size: 12px; }
  .wide { width: 1600px; height: 10px; }
</style>
</head>
<body>
  <div class="eyebrow">Migration Settings</div>
  <h1>✨ Configure Migration Settings</h1>
  <p class="trunc">Backfill personal runs while keeping club race maps completely intact across regions</p>
  <small>Drag the slider to adjust your preference.</small>
  <button type="button" class="invisible-btn" id="dead">Edit inputs</button>
  <span class="broken-hidden" hidden>Leaked hidden badge</span>
  <a href="#">Learn more</a>
  <div id="closed-drawer" hidden><textarea id="drawer-note">collapsed sub-16px note</textarea></div>
  <input type="text" value="small mobile text">
  <div class="trap"><button type="button" id="trapped">Hidden trap</button></div>
  <div class="wide"></div>
  <script>
    document.getElementById('trapped').addEventListener('click', () => {});
  </script>
</body>
</html>
"""


class CheckUITests(unittest.TestCase):
    def audit_fragment(self, fragment, **options):
        if not check_ui.find_chrome():
            self.skipTest(check_ui.NO_BROWSER)
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "probe.html"
            page.write_text(GOOD_HTML.replace("<main>", "<main>" + fragment), encoding="utf-8")
            return check_ui.audit_target(str(page), **options)

    def test_contrast_uses_the_same_threshold_across_scripts(self):
        report = self.audit_fragment("""
          <section style="font:16px sans-serif; color:#7a7a7a; background:white">
            <p id="en">Saved</p><p id="el" lang="el">Αποθηκεύτηκε</p>
            <p id="ar" lang="ar" dir="rtl">تم الحفظ</p>
            <p id="num">١٢</p><p id="mixed" lang="ar">تم الحفظ 2</p>
            <p id="ok" style="color:#767676">Saved</p>
            <p id="punctuation">···</p>
          </section>
        """)
        self.assertEqual(report["errors"], [])
        for result in report["viewports"].values():
            warnings = result["warnings"]
            self.assertEqual(len(warnings), 5, warnings)
            for label, warning in zip(("en", "el", "ar", "num", "mixed"), warnings):
                self.assertIn("4.29:1, target >=4.5:1", warning)
                self.assertIn(f"p#{label} ", warning)

    def test_large_text_has_a_separate_minimum(self):
        report = self.audit_fragment("""
          <section style="font:18pt sans-serif; color:#888; background:white">
            <p>Large enough</p>
            <p style="font:bold 14pt sans-serif">Bold enough</p>
            <p id="small" style="font:600 14pt sans-serif">Semibold</p>
            <p id="light" style="color:#999">Below three</p>
          </section>
        """)
        for result in report["viewports"].values():
            warnings = result["warnings"]
            self.assertEqual(len(warnings), 2, warnings)
            self.assertIn("target >=4.5:1): p#small", warnings[0])
            self.assertIn("target >=3:1): p#light", warnings[1])

    def test_rounding_does_not_change_or_obscure_the_contrast_result(self):
        # These are 4.49986:1 and 4.50003:1 respectively. Both round to 4.50:1.
        report = self.audit_fragment("""
          <section style="font:16px sans-serif; background:white">
            <p id="below" style="color:#77767c">Below</p>
            <p id="above" style="color:#71796f">Above</p>
          </section>
        """, viewports=check_ui.VIEWPORTS[:1])
        self.assertEqual(len(report["warnings"]), 1)
        self.assertIn("p#below", report["warnings"][0])
        self.assertIn("just below 4.5:1", report["warnings"][0])

    def test_closed_select_checks_only_the_displayed_option(self):
        report = self.audit_fragment("""
          <style>
            select { appearance: none; font: 16px monospace; height: 48px; width: 110px;
                     padding: 0 24px 0 8px; border: 1px solid; }
          </style>
          <select id="fits"><option>Editor</option><option>On-call supervisor</option></select>
          <select id="large" style="font-size:32px"><option>Editor</option></select>
          <select id="label"><option label="On-call supervisor">Lead</option></select>
          <select id="collapsed" hidden><option>On-call supervisor</option></select>
          <select id="list" multiple><option selected>On-call supervisor</option></select>
        """)
        for result in report["viewports"].values():
            self.assertEqual(result["errors"], [])
            warnings = result["warnings"]
            self.assertEqual(len(warnings), 2, warnings)
            for tag, warning in zip(("select#large", "select#label"), warnings):
                self.assertIn("selected option may be clipped", warning)
                self.assertIn(tag, warning)

    def test_choice_text_can_escape_its_border_without_page_overflow(self):
        report = self.audit_fragment("""
          <style>
            .choice { display:flex; align-items:center; gap:8px; border:1px solid;
                      width:102px; min-height:48px; font:16px monospace }
            .choice input { margin:0; flex:0 0 16px }
          </style>
          <label class="choice"><input type="radio">Viewer</label>
          <label class="choice" style="font-size:32px" id="large"><input type="radio">Viewer</label>
          <label class="choice" style="font-size:32px; width:100%"><input type="radio">Viewer</label>
        """)
        for result in report["viewports"].values():
            self.assertEqual(result["errors"], [])
            self.assertEqual(len(result["warnings"]), 1, result)
            self.assertIn("choice text extends outside its label", result["warnings"][0])
            self.assertIn("label#large", result["warnings"][0])

    def test_double_text_keeps_root_units_and_scales_nested_text_once_per_viewport(self):
        fragment = """
          <style>input { max-width: 100% }</style>
          <div style="font:16px monospace"><div><div>
            <select id="role" style="font:inherit; appearance:none; width:7rem;
              padding-inline:8px 24px; height:48px; border:1px solid">
              <option>Editor</option>
            </select>
          </div></div></div>
        """
        with tempfile.TemporaryDirectory() as tmp:
            normal = self.audit_fragment(fragment, shots_dir=tmp)
            large = self.audit_fragment(fragment, shots_dir=tmp, double_text=True)
            self.assertEqual(normal["warnings"], [])
            self.assertEqual(large["textScale"], 2)
            self.assertEqual(len(list(Path(tmp).glob("*.png"))), 6)
            labels = []
            for result in large["viewports"].values():
                warnings = [w for w in result["warnings"] if "select#role" in w]
                self.assertEqual(len(warnings), 1, warnings)
                self.assertIn("in 78px", warnings[0])
                labels.append(warnings[0])
            self.assertEqual(len(set(labels)), 1, labels)

    def test_explicit_scheme_beats_the_system_preference(self):
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                report = self.audit_fragment(f"""
                  <style>
                    :root {{ color-scheme: {theme} }}
                    body {{ background: transparent }}
                  </style>
                  <p>Inherited ink on the browser canvas</p>
                  <p id="bad" style="color:Canvas">Missing on that canvas</p>
                """)
                for result in report["viewports"].values():
                    self.assertEqual(result["warnings"], [])
                    self.assertEqual(len(result["errors"]), 1, result)
                    self.assertIn("p#bad", result["errors"][0])

    def test_hidden_tab_candidates_and_observed_stops(self):
        fragment = """
          <button id="first" onclick="void 0">Start</button>
          <button aria-hidden="true" id="self">Visit</button>
          <section aria-hidden="true">
            <button id="nested" aria-hidden="false">Visit</button>
            <button id="aria" aria-disabled="true">Visit</button>
            <button id="native" disabled tabindex="0">Skip</button>
            <fieldset disabled><button id="fieldset">Skip</button></fieldset>
            <button id="negative" tabindex="-2">Skip</button>
            <button id="none" hidden>Skip</button>
            <button id="invisible" style="visibility:hidden">Skip</button>
            <div inert><button id="inert">Skip</button></div>
            <div style="content-visibility:hidden"><button id="skipped">Skip</button></div>
            <details><summary tabindex="-1">More</summary><button id="closed">Skip</button></details>
            <input id="hidden" type="hidden" tabindex="0">
            <a href="#end" id="sentinel">Jump</a>
          </section>
          <button id="end" onclick="void 0">Finish</button>
          <script>
            document.addEventListener('focusin', e => {
              if (e.target.id === 'sentinel') document.getElementById('end').focus();
            });
          </script>
        """
        for active in (False, True):
            report = self.audit_fragment(fragment, tab_order=active)
            self.assertEqual(report["errors"], [])
            for result in report["viewports"].values():
                warnings = result["warnings"]
                expected = ["button#self", "button#nested", "button#aria"]
                if active:
                    self.assertIn("button#end", " ".join(result["tabOrder"]))
                else:
                    self.assertNotIn("tabOrder", result)
                    expected.append("a#sentinel")
                self.assertEqual(len(warnings), len(expected), warnings)
                for tag, warning in zip(expected, warnings):
                    self.assertIn(tag, warning)
                    self.assertIn("aria-hidden", warning)
                    self.assertIn("Tab reached" if active else "possible Tab stop", warning)

    def test_tab_order_uses_real_keys_without_affecting_resting_captures(self):
        fragment = """
          <button onclick="void 0">Continue</button><button onclick="void 0">Continue</button>
          <div aria-hidden="true"><button hidden id="appears">New</button></div>
          <script>
            document.addEventListener('keydown', e => {
              if (e.isTrusted && e.key === 'Tab') {
                document.getElementById('appears').hidden = false;
                document.querySelector('main').style.background = 'salmon';
              }
            });
          </script>
        """
        with tempfile.TemporaryDirectory() as tmp:
            baseline = self.audit_fragment(fragment, shots_dir=Path(tmp) / "before")
            self.assertEqual(baseline["warnings"], [])
            checked = self.audit_fragment(fragment, shots_dir=Path(tmp) / "after", tab_order=True)
            for key, result in checked["viewports"].items():
                self.assertEqual(Path(checked["shots"][key]).read_bytes(), Path(baseline["shots"][key]).read_bytes())
                self.assertIn("button#appears", " ".join(result["warnings"]))
                self.assertEqual(len([s for s in result["tabOrder"] if "Continue" in s]), 2)

    def test_tab_order_wraps_past_autofocus(self):
        report = self.audit_fragment("""
          <button aria-hidden="true" id="earlier">Open</button>
          <button autofocus onclick="void 0">Start here</button>
        """, tab_order=True, viewports=check_ui.VIEWPORTS[:1])
        self.assertIn("button#earlier", " ".join(report["warnings"]))

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux Chromium socket paths")
    def test_cli_with_long_temp_directory(self):
        if not check_ui.find_chrome():
            self.skipTest(check_ui.NO_BROWSER)
        with tempfile.TemporaryDirectory() as tmp:
            private = Path(tmp) / ("isolated-" * 10)
            private.mkdir()
            page = Path(tmp) / "probe.html"
            page.write_text(GOOD_HTML, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-I", check_ui.__file__, str(page), "--widths", "390x844", "--tab-order", "--json"],
                env=dict(os.environ, TMPDIR=str(private)), capture_output=True, check=False, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["warnings"], [])
            self.assertEqual(report["viewports"]["mobile-390"]["tabOrder"], [
                "input#note", "button#apply (Apply zero offset)",
            ])
            self.assertEqual(list(private.glob("ui-*")), [])

    def test_target_to_url_rejects_missing_file(self):
        with self.assertRaises(SystemExit):
            check_ui.target_to_url("/nonexistent/ui/page.html")

    def test_clean_page_passes_all_viewports_and_saves_shots(self):
        chrome = check_ui.find_chrome()
        if not chrome:
            self.skipTest(check_ui.NO_BROWSER)
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "good.html"
            shots = Path(tmp) / "shots"
            page.write_text(GOOD_HTML, encoding="utf-8")
            report = check_ui.audit_target(str(page), shots_dir=str(shots), chrome=chrome)
            self.assertEqual(report["errors"], [], f"unexpected errors: {report['errors']}")
            self.assertEqual(report["warnings"], [], f"unexpected warnings: {report['warnings']}")
            self.assertEqual(report["viewports"]["mobile-390"]["size"], "390x844")
            for name in ("desktop-light", "desktop-dark", "mobile-390"):
                png = shots / f"{name}.png"
                self.assertTrue(png.is_file() and png.stat().st_size > 500, f"missing screenshot {png}")

    def test_slop_page_flags_durable_defects(self):
        chrome = check_ui.find_chrome()
        if not chrome:
            self.skipTest(check_ui.NO_BROWSER)
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "slop.html"
            page.write_text(SLOP_HTML, encoding="utf-8")
            report = check_ui.audit_target(str(page), chrome=chrome)
            joined_errors = "\n".join(report["errors"])
            joined_warnings = "\n".join(report["warnings"])
            self.assertIn("horizontal overflow", joined_errors)
            self.assertIn("overrides [hidden] attribute", joined_errors)
            self.assertIn("artificially truncated text", joined_errors)
            self.assertIn("invisible text", joined_errors)
            self.assertIn("decorative/inert control", joined_errors)
            self.assertIn("inert placeholder link", joined_errors)
            self.assertIn("focus trap in hidden container", joined_errors)
            self.assertIn("mobile input font-size is 12px", joined_errors)
            self.assertIn("mobile input font-size is 13px", joined_errors)
            self.assertIn("emoji in UI chrome", joined_warnings)
            self.assertIn("eyebrow restates adjacent heading", joined_warnings)
            self.assertIn("instructional hint prose", joined_warnings)

    def test_svg_label_size_uses_rendered_scale(self):
        chrome = check_ui.find_chrome()
        if not chrome:
            self.skipTest(check_ui.NO_BROWSER)
        chart = """
          <svg width="100%" viewBox="0 0 680 100" aria-hidden="true">
            <text y="20" font-size="12">07:00 <tspan>start</tspan></text>
            <text y="40"><tspan font-size="12">21 °C</tspan></text>
            <text y="70" font-size="24">Noon</text>
            <text y="80" font-size="8" visibility="hidden">Hidden</text>
            <g transform="rotate(90)"><text font-size="24">Rotated</text></g>
          </svg>
          <small>Illustrative simulation</small>
        """
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "chart.html"
            page.write_text(GOOD_HTML.replace("<main>", "<main>" + chart), encoding="utf-8")
            report = check_ui.audit_target(str(page), chrome=chrome)
            self.assertEqual(report["errors"], [])
            warnings = report["warnings"]
            self.assertEqual(len(warnings), 2, warnings)
            for warning in warnings:
                self.assertIn("[mobile-390] small SVG label", warning)
                self.assertIn("6.3px", warning)
            self.assertIn("07:00", warnings[0])
            self.assertIn("21 °C", warnings[1])

    def test_theme_transition_does_not_cause_false_contrast_error(self):
        chrome = check_ui.find_chrome()
        if not chrome:
            self.skipTest(check_ui.NO_BROWSER)
        transitional_html = GOOD_HTML.replace(
            "cursor: pointer;",
            "cursor: pointer; transition: background-color 160ms ease-out, color 160ms ease-out;",
        )
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "trans.html"
            page.write_text(transitional_html, encoding="utf-8")
            report = check_ui.audit_target(str(page), chrome=chrome)
            self.assertEqual(report["errors"], [], f"false transition errors: {report['errors']}")

    def test_mobile_viewport_autoscale_overflow_is_caught(self):
        chrome = check_ui.find_chrome()
        if not chrome:
            self.skipTest(check_ui.NO_BROWSER)
        unscaled_html = GOOD_HTML.replace(
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            "",
        )
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "noviewport.html"
            page.write_text(unscaled_html, encoding="utf-8")
            report = check_ui.audit_target(str(page), chrome=chrome)
            self.assertTrue(
                any("viewport scaled to" in e for e in report["errors"]),
                f"expected mobile viewport scaling error, got {report['errors']}",
            )

    def test_cli_exit_codes(self):
        chrome = check_ui.find_chrome()
        if not chrome:
            self.skipTest(check_ui.NO_BROWSER)
        script = Path(__file__).resolve().parent / "check_ui.py"
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "good.html"
            bad = Path(tmp) / "bad.html"
            good.write_text(GOOD_HTML, encoding="utf-8")
            bad.write_text(SLOP_HTML, encoding="utf-8")
            r_good = subprocess.run([sys.executable, "-I", str(script), str(good)], capture_output=True, text=True, check=False)
            self.assertEqual(r_good.returncode, 0, r_good.stdout + r_good.stderr)
            r_bad = subprocess.run([sys.executable, "-I", str(script), str(bad)], capture_output=True, text=True, check=False)
            self.assertEqual(r_bad.returncode, 1, r_bad.stdout + r_bad.stderr)


    def test_custom_widths_flag(self):
        chrome = check_ui.find_chrome()
        if not chrome:
            self.skipTest(check_ui.NO_BROWSER)
        vps = check_ui.parse_viewports("728x800:light,320x720")
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "good.html"
            page.write_text(GOOD_HTML, encoding="utf-8")
            report = check_ui.audit_target(str(page), chrome=chrome, viewports=vps)
            self.assertEqual(report["errors"], [], f"unexpected errors: {report['errors']}")
            self.assertEqual(report["viewports"]["view-728-light"]["size"], "728x800")
            self.assertEqual(report["viewports"]["mobile-320"]["size"], "320x720")


if __name__ == "__main__":
    unittest.main()
