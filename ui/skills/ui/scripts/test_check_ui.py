#!/usr/bin/env python3
"""Tests for check_ui.py. Browser checks skip cleanly with the fix named if no Chromium/Chrome is installed."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_ui  # noqa: E402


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
            r_good = subprocess.run([sys.executable, "-I", str(script), str(good)], capture_output=True, text=True)
            self.assertEqual(r_good.returncode, 0, r_good.stdout + r_good.stderr)
            r_bad = subprocess.run([sys.executable, "-I", str(script), str(bad)], capture_output=True, text=True)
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
