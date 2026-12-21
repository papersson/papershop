"""Exercise the installed skill layout and its offline pages with no network."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1] / "skills" / "decisions"
CHROME = (
    os.environ.get("CHROME_BIN")
    or os.environ.get("AGENT_BROWSER_EXECUTABLE_PATH")
    or shutil.which("chromium")
    or shutil.which("google-chrome")
    or shutil.which("chromium-browser")
    or ""
)


def render(*args, data=None, ok=True):
    result = subprocess.run(
        [sys.executable, "-I", SKILL / "scripts/render.py", *args],
        input=json.dumps(data).encode(),
        capture_output=True,
        timeout=15,
    )
    if (result.returncode == 0) != ok:
        raise AssertionError(result.stderr.decode())
    return result.stdout.decode()


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.spec = {
            "question": 'Change <scope> & "audience"?',
            "recommendation": "Prefer a draft.",
            "options": [
                {"label": "Draft", "reply": "Leave it as a draft."},
                {"label": "Publish", "reply": "Publish </script><img src=x>."},
            ],
        }

    def test_escaped_script_free_choice(self):
        page = render(data=self.spec)
        self.assertIn("Change &lt;scope&gt; &amp; &quot;audience&quot;?", page)
        self.assertIn("Publish &lt;/script&gt;&lt;img src=x&gt;.", page)
        self.assertNotIn("<img", page)
        self.assertIn('<ol id="answers">', page.split("<script>")[0])

    def test_invalid_input_and_existing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "existing.html"
            out.write_text("original")
            render("-o", out, data=self.spec, ok=False)
            self.assertEqual(out.read_text(), "original")
            render("--page", out, ok=False)
        self.spec["options"][0]["label"] = " publish "
        render(data=self.spec, ok=False)
        self.spec["options"].pop()
        render(data=self.spec, ok=False)
        render(data={"question": "missing fields"}, ok=False)

    def test_sqlite_example_matches_real_transactions(self):
        subprocess.run(
            [sys.executable, "-I", SKILL / "examples/import_runs.py"],
            check=True,
            timeout=15,
            capture_output=True,
        )

    def test_references_and_bundling(self):
        for doc in SKILL.rglob("*.md"):
            for target in re.findall(r"\]\(([^)]+)\)", doc.read_text(encoding="utf-8")):
                path = (doc.parent / target).resolve()
                self.assertIn(SKILL, path.parents)
                self.assertTrue(path.is_file(), path)
        for example in (SKILL / "examples").glob("*.html"):
            with self.subTest(example=example):
                page = render("--page", example)
                self.assertNotIn("../assets/", page)
                self.assertNotRegex(page, r"<(?:script|img|link)\b[^>]+(?:src|href)=")


@unittest.skipUnless(CHROME, "set CHROME_BIN to Chrome or Chromium to run interaction tests")
class InteractionTests(unittest.TestCase):
    def check_page(self, name, test):
        page = render("--page", SKILL / "examples" / f"{name}.html")
        probe = (
            """
        <script>
        (async () => {
          const pick = i => document.querySelectorAll('#options input')[i].click();
          const reply = () => document.querySelector('#reply').value;
          const assert = (ok,why) => {if(!ok) throw Error(why)};
          const change = (el,value) => {
            el.value=value;
            el.dispatchEvent(new Event('change'));
          };
          assert(document.documentElement.scrollWidth <= innerWidth, "overflow");
        """
            + test
            + """
          document.body.dataset.test='passed';
        })().catch(e=>{document.body.dataset.test=e.message});
        </script>
        """
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "decision.html"
            path.write_text(page.replace("</body>", probe + "</body>"), encoding="utf-8")
            result = subprocess.run(
                [
                    CHROME,
                    "--headless",
                    "--no-first-run",
                    "--disable-gpu",
                    "--disable-background-networking",
                    "--window-size=390,850",
                    "--virtual-time-budget=500",
                    "--dump-dom",
                    path.as_uri(),
                ],
                capture_output=True,
                timeout=30,
                check=True,
            )
        match = re.search(r'<body[^>]*data-test="([^"]+)"', result.stdout.decode())
        if match is None:
            self.fail(f"{name} did not finish")
        self.assertEqual(match[1], "passed", name)

    def test_branch_drafts_and_denied_clipboard(self):
        self.check_page(
            "waitlist",
            """
          change($('#child'),'24');
          $('#edit').click();
          $('#reply').value='Keep my 24 hour hold';
          $('#reply').dispatchEvent(new Event('input'));
          pick(1);
          assert(!reply().includes('hour'), 'stale deadline');
          change($('#child'),'club');
          assert(reply().includes('all club members'),'wrong audience');
          pick(0);
          assert(reply()==='Keep my 24 hour hold','lost edit');
          change($('#child'),'2');
          assert(reply().includes('2 hours') && !reply().includes('24'), 'wrong branch');
          Object.defineProperty(navigator,'clipboard',{value:{writeText:async()=>{throw Error()}}});
          await $('#copy').onclick();
          assert(document.activeElement===$('#reply') && $('#reply').selectionStart===0
              && $('#reply').selectionEnd===reply().length,'fallback selection');
        """,
        )

    def test_counterexamples(self):
        self.check_page(
            "api",
            """
          assert(!$('.repeat'),'cursor duplicate');
          pick(1);
          assert($('.flag') && JSON.parse($('#response').innerText).runs[0].id===42,'missing duplicate');
          $('#sync').click();
          assert(!$('.repeat'),'false duplicate');
        """,
        )
        self.check_page(
            "recovery",
            """
          const before=reply();
          $('#day').value='7';
          $('#day').dispatchEvent(new Event('input'));
          assert($('.gone') && reply()===before,'slider changed authorization or recovery boundary');
        """,
        )
        self.check_page(
            "visual",
            """
          $('button[data-cover="1"]').click();
          $('#toggle').click();
          assert($('.mini') && reply().includes('course'),'lost cover choice');
        """,
        )
        self.check_page(
            "architecture",
            """
          const jobs=()=>document.querySelectorAll('[data-when]').length;
          assert(jobs()===1,'duplicate worker job');
          change($('#scenario'),'other');
          assert(jobs()===2,'different jobs merged');
          change($('#scenario'),'same');
          pick(1);
          assert(jobs()===2,'misses merged across servers');
        """,
        )


if __name__ == "__main__":
    unittest.main()
