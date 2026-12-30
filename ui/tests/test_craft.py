"""Exercise the examples a reader can copy, in the same browser as the UI checker."""
import re
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills/ui"
sys.path.insert(0, str(SKILL / "scripts"))
import check_ui


class CraftExamples(unittest.TestCase):
    def test_closed_disclosure_and_changing_labels(self):
        chrome = check_ui.find_chrome()
        if not chrome:
            self.skipTest(check_ui.NO_BROWSER)
        craft = (SKILL / "references/craft.md").read_text(encoding="utf-8")
        css = "\n".join(re.findall(r"```css\n(.*?)\n```", craft, re.DOTALL))
        html = "\n".join(re.findall(r"```html\n(.*?)\n```", craft, re.DOTALL))
        with tempfile.TemporaryDirectory() as tmp, check_ui.browser_session(chrome) as cdp:
            page = Path(tmp) / "examples.html"
            page.write_text(f"""<!doctype html><style>{css}</style>{html}
              <button id="after">After</button>""", encoding="utf-8")
            cdp.call("Page.enable")
            check_ui.navigate(cdp, page.as_uri())
            result = cdp.call("Runtime.evaluate", {
                "expression": """
                  (() => {
                    const width = s => document.querySelector(s).getBoundingClientRect().width
                    const sizes = () => [width('.btn-lock'), width('.num-lock')]
                    const before = sizes()
                    document.querySelector('.btn-lock').dataset.copied = 'true'
                    document.querySelector('#live-clock').textContent = '10:00'
                    const height = () => document.querySelector('.disclosure-inner').getBoundingClientRect().height
                    const drawer = document.querySelector('.disclosure')
                    const closed = height()
                    drawer.dataset.open = 'true'
                    const open = height()
                    drawer.dataset.open = 'false'
                    return {before, after: sizes(), closed, open}
                  })()
                """,
                "returnByValue": True,
            })
            self.assertNotIn("exceptionDetails", result)
            measurements = result["result"]["value"]
            self.assertEqual(measurements["before"], measurements["after"])
            self.assertEqual(measurements["closed"], 0)
            self.assertGreater(measurements["open"], 0)
            stops = check_ui.check_tab_order(cdp, [])
            self.assertEqual(len(stops), 2, stops)
            self.assertIn("Copied", stops[0])
            self.assertIn("button#after", stops[1])


if __name__ == "__main__":
    unittest.main()
