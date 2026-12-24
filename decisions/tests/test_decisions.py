"""Exercise the installed skill layout and its offline pages with no network."""

import html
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
MAC_CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
CHROME = (
    os.environ.get("CHROME_BIN")
    or os.environ.get("AGENT_BROWSER_EXECUTABLE_PATH")
    or shutil.which("chromium")
    or shutil.which("google-chrome")
    or shutil.which("chromium-browser")
    or (str(MAC_CHROME) if MAC_CHROME.is_file() else "")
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

    def test_progress_only_for_known_sequences(self):
        self.assertNotIn('class="progress"', render(data=self.spec))
        self.assertNotIn('class="progress"', render(data=dict(self.spec, progress=[1, 1])))
        self.assertIn("Decision 2 of 3", render(data=dict(self.spec, progress=[2, 3])))
        for invalid in ([True, 2], [0, 1], [4, 3], [1], "2 of 3", None):
            with self.subTest(progress=invalid):
                render(data=dict(self.spec, progress=invalid), ok=False)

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
    def check_page(self, name, test, *, width=390, data=None):
        page = render(data=data) if data else render("--page", SKILL / "examples" / f"{name}.html")
        probe = (
            """
        <script>
        (async () => {
          if (innerWidth !== Number(frameElement.width)) throw Error('wrong viewport');
          const pick = i => document.querySelectorAll('#options input')[i].click();
          const reply = () => document.querySelector('#reply').value;
          const assert = (ok,why) => {if(!ok) throw Error(why)};
          const change = (el,value) => {
            el.value=value;
            el.dispatchEvent(new Event('change'));
          };
          const card = document.querySelector('.decision');
          const checkLayout = () => {
            assert(document.documentElement.scrollWidth <= innerWidth, "overflow");
            assert(card && document.querySelectorAll('.decision').length === 1,'one card');
            const style = getComputedStyle(card);
            for (const edge of ['Top','Right','Bottom','Left']) {
              assert(parseFloat(style['border'+edge+'Width']) >= 1 &&
                style['border'+edge+'Color'] !== 'rgba(0, 0, 0, 0)','missing border');
            }
            const box = card.getBoundingClientRect();
            for (const selector of ['#question', 'p', '#options', '#edit', '#copy']) {
              assert(card.querySelector(selector)?.getClientRects().length, selector+' missing');
            }
            for (const el of document.querySelectorAll('p, #evidence, footer, #reply, .pick, button')) {
              const rect = el.getBoundingClientRect();
              if (!rect.width) continue;
              assert(card.contains(el) && rect.left >= box.left && rect.right <= box.right &&
                rect.top >= box.top && rect.bottom <= box.bottom, el.tagName+' outside card');
            }
          };
          checkLayout();
        """
            + test
            + """
          checkLayout();
          parent.document.body.dataset.test='passed';
        })().catch(e=>{parent.document.body.dataset.test=e.message});
        </script>
        """
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "decision.html"
            # Chrome can clamp the outer window to 500px. Use an exact CSS viewport.
            content = page.replace("</body>", probe + "</body>")
            path.write_text(
                f'<!doctype html><meta charset="utf-8"><body><iframe width="{width}" '
                f'height="1600" srcdoc="{html.escape(content)}"></iframe></body>',
                encoding="utf-8",
            )
            result = subprocess.run(
                [
                    CHROME,
                    "--headless",
                    "--no-first-run",
                    "--disable-gpu",
                    "--disable-background-networking",
                    f"--user-data-dir={tmp}/profile",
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

    def test_simple_card_edit_switch_and_copy(self):
        self.check_page(
            "simple",
            """
          const draft = document.querySelector('#reply');
          document.querySelector('#edit').click();
          draft.value = 'Use the short version for Tuesday.';
          draft.dispatchEvent(new Event('input'));
          pick(1);
          assert(reply() === 'Keep the full report.', 'wrong alternative');
          pick(0);
          let copied;
          Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{copied=text}}});
          await document.querySelector('#copy').onclick();
          assert(copied === 'Use the short version for Tuesday.', 'wrong draft copied');
            """,
            width=728,
            data={
                "question": "How long should the weekly report be?",
                "recommendation": "I’d send a summary unless the team needs the raw figures.",
                "options": [
                    {"label": "Summary", "reply": "Use the short version."},
                    {"label": "Full report", "reply": "Keep the full report."},
                ],
            },
        )

    def test_remaining_examples_on_small_phones(self):
        self.check_page("coding", """
          pick(1);
          assert(document.querySelector('[data-kind="Rolled back"]'), 'lost rollback');
        """, width=320)
        self.check_page("member-access", """
          pick(2);
          assert($('#msg1').dataset.shown === 'true','history not visible');
          pick(0);
          assert($('#msg1').dataset.shown === 'false','old message exposed');
        """, width=320)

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
