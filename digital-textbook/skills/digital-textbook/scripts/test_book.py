#!/usr/bin/env python3
"""python3 -I test_book.py"""
import json, shutil, sys, tempfile, unittest
sys.dont_write_bytecode = True
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build, check

ONE = '''<header id="introduction" data-title="Introduction"><h1>Tides</h1><p class="lead">The sea goes out twice a day and comes back.</p></header>'''
TWO = '''<section id="pull"><h2>What pulls?</h2><p>A <dfn>tide</dfn> is a rise. See <a href="#introduction">the start</a>.</p>
<h3>Twice</h3><p>Two bulges.</p><details class="answer"><summary>Answer</summary><h3>The far side</h3><p>It lags.</p></details></section>'''


class Books(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = build.new(Path(self.tmp.name) / "tides")
        (self.dir / "book.json").write_text('{"id":"tides","title":"Tides","parts":[{"title":"Sea","chapters":["introduction.html","pull.html"]}]}')
        self.write(ONE, TWO)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, one, two):
        (self.dir / "chapters/introduction.html").write_text(one)
        (self.dir / "chapters/pull.html").write_text(two)

    def page(self):
        return build.build(self.dir).read_text()

    def test_a_sound_book_has_no_faults(self):
        self.assertEqual(check.check(self.page())[0], [])

    def test_ids_survive_an_insertion_and_are_never_reused(self):
        self.page()
        path = self.dir / "chapters/pull.html"
        first = path.read_text()
        self.assertIn('<h2 id="pull-1">What pulls?', first)
        path.write_text(first.replace('<h3 id="pull-3">', '<p>New.</p><h3 id="pull-3">'))
        self.page()
        second = path.read_text()
        self.assertIn('<h3 id="pull-3">Twice', second)
        new = second.split("New.")[0].rsplit('id="', 1)[1].split('"')[0]
        self.assertNotIn(f'"{new}"', first)
        path.write_text(second.replace(f'<p id="{new}">New.</p>', "<p>Other.</p>"))
        self.page()
        self.assertNotIn(f'"{new}"', path.read_text())

    def test_building_twice_changes_nothing(self):
        self.assertEqual(self.page(), self.page())

    def test_the_contents_do_not_give_away_an_answer(self):
        outline = self.page().split('<nav id="outline"')[1].split("</nav>")[0]
        self.assertIn("Twice", outline)
        self.assertNotIn("The far side", outline)

    def test_a_book_of_one_chapter_lists_its_sections(self):
        (self.dir / "book.json").write_text('{"id":"tides","title":"Tides","parts":[{"chapters":["introduction.html"]}]}')
        self.write('<article id="tides"><h1>Tides</h1><p>In and out.</p><h2>What pulls?</h2><p>The moon.</p></article>', "")
        page = self.page()
        outline = page.split('<nav id="outline"')[1].split("</nav>")[0]
        self.assertIn('<a href="#tides-3">What pulls?</a>', outline)
        self.assertNotIn("data-n", outline)
        self.assertEqual(check.check(page)[0], [])

    def test_a_section_can_have_a_short_title_for_the_contents(self):
        self.write(ONE, TWO.replace("<h3>Twice</h3>", '<h3 data-title="Twice">Why does it happen twice a day?</h3>'))
        outline = self.page().split('<nav id="outline"')[1].split("</nav>")[0]
        self.assertIn('<a href="#pull-3">Twice</a>', outline)
        self.assertNotIn("Why does it", outline)

    def test_a_drawing_is_put_in_without_changing_the_chapter(self):
        (self.dir / "figures").mkdir()
        (self.dir / "figures/moon.svg").write_text('<svg aria-label="The moon"></svg>')
        self.write(ONE, TWO.replace("Two bulges.</p>", "Two bulges.</p><figure><!-- put moon.svg --><figcaption>Moon</figcaption></figure>"))
        page = self.page()
        self.assertIn('<svg aria-label="The moon">', page)
        self.assertIn("<!-- put moon.svg -->", (self.dir / "chapters/pull.html").read_text())
        self.assertEqual(check.check(page)[0], [])

    def test_two_folders_with_the_same_name_get_different_ids(self):
        ids = {json.loads((build.new(Path(self.tmp.name) / d / "book") / "book.json").read_text())["id"] for d in "ab"}
        self.assertEqual(len(ids), 2)

    def test_faults_are_found(self):
        self.write(ONE, TWO.replace("#introduction", "#gone").replace("Two bulges.", 'Two <img src="https://x.test/a.png">'
                   ).replace("<h3>Twice", '<figure><svg></svg></figure><h3 id="pull">Twice'))
        found = " ".join(check.check(self.page())[0])
        for part in ("#gone", "x.test", "two elements", "no caption", "aria-label"):
            self.assertIn(part, found)

    def test_a_question_in_a_figure(self):
        ask = '''<figure><figcaption>When is it high?</figcaption><div class="question"><p>The moon is overhead at noon. <strong>Choose the next high tide.</strong></p>
<ol><li><div class="option">18:00</div><p class="why">Low water.</p></li><li data-right><div class="option">00:25</div><p class="why">The far bulge.</p></li></ol></div></figure>'''
        cases = ((ask, None), (ask.replace(' class="option">18', '>18'), "1 choices"), (ask.replace("<li>", "<li data-right>"), "2 right answers"),
                 (ask.replace(' class="why"', ""), "never says"),
                 (ask.replace("</div><p class=\"why\">", "<span class=\"why\">").replace("</p></li>", "</span></div></li>"), "whether the choice was right"),
                 (ask.replace("</figure>", "<button>More</button></figure>"), "scripts off"))
        for figure, fault in cases:
            self.write(ONE, TWO.replace("<p>Two bulges.</p>", "<p>Two bulges.</p>" + figure))
            found = check.check(self.page())[0]
            self.assertEqual(len(found), bool(fault), found)
            self.assertIn(fault or "", " ".join(found))

    def test_passages_that_have_gone_are_listed_until_they_have_a_new_home(self):
        old = self.page()
        self.assertEqual(check.gone(old, old), [])
        path = self.dir / "chapters/pull.html"
        path.write_text(path.read_text().replace('<p id="pull-4">Two bulges.</p>', ""))
        lines = check.gone(old, self.page())
        self.assertEqual(len(lines), 1)
        self.assertIn("pull-4 is gone", lines[0])
        path.write_text(path.read_text().replace('<p id="pull-2">', '<p id="pull-2"><span id="pull-4" data-moved></span>'))
        page = self.page()
        self.assertEqual((check.gone(old, page), check.check(page)[0]), ([], []))

    def test_a_quote_inside_a_figure_keeps_its_own_address(self):
        old = '<main><figure id="print"><p id="key">The <em>second</em> impression.</p></figure></main>'
        new = '<nav id="key"></nav><main><figure id="print"><p id="replacement">New.</p></figure></main>'
        missing = check.gone(old, new)
        self.assertEqual(len(missing), 1)
        self.assertIn('key is gone: "The second impression.', missing[0])
        moved = new.replace(' id="key"', '').replace('New.', '<span id="key" data-moved></span>New.')
        self.assertEqual(check.gone(old, moved), [])
        self.assertEqual(len(check.gone(moved, new)), 1)

    def test_a_term_used_before_its_definition_is_reported(self):
        self.write(ONE.replace("The sea", "The tide"), TWO)
        self.assertTrue(any('"tide" is used 1 time' in n for n in check.check(self.page())[1]))


class Reader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise unittest.SkipTest("The browser cases need Playwright and Chromium, as for check.py --browser")
        engine = sync_playwright().start()
        cls.addClassCleanup(engine.stop)
        exe = shutil.which("chromium") or shutil.which("google-chrome") or engine.chromium.executable_path
        if not Path(exe).is_file():
            raise unittest.SkipTest("The browser cases need Chromium, as for check.py --browser")
        cls.browser = engine.chromium.launch(executable_path=exe)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = build.new(Path(tmp.name) / "prints")
        story = "<p>A print takes two impressions.</p>" * 40
        for key in ("first", "second"):
            story += f'<figure id="{key}" class="panel"><figcaption>{key}</figcaption><p>Ink.</p></figure>'
        (self.dir / "chapters/introduction.html").write_text(ONE.replace("</header>", story + "</header>"))
        self.page = self.browser.new_page(offline=True, viewport={"width": 1216, "height": 900}, reduced_motion="reduce")
        self.addCleanup(self.page.close)
        self.page.goto(build.build(self.dir).as_uri())

    def test_margins_and_neighbouring_figures(self):
        self.assertTrue(self.page.locator("#outline").is_visible())
        self.assertEqual(self.page.evaluate(check.LAYOUT), [])
        self.page.add_style_tag(content="#first{margin-left:-6rem} #second{width:120vw;transform:translateY(-5rem)}")
        issues = " ".join(self.page.evaluate(check.LAYOUT))
        for problem in ("behind the contents", "scrolls", "overlap"):
            self.assertIn(problem, issues)

    def test_return_link_after_reloading(self):
        self.assertEqual(check.check_return(self.page), [])
        (self.dir / "figures.js").write_text("document.querySelector('#resume')?.remove();")
        self.page.goto(build.build(self.dir).as_uri())
        self.assertIn("link back", " ".join(check.check_return(self.page)))


if __name__ == "__main__":
    unittest.main()
