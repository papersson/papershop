#!/usr/bin/env python3
"""Tests for the page scripts: the click list lint, the starter page, and the checker on good and
deliberately broken pages. The browser tests need a headless Chrome and are skipped, with the fix
named, on a machine without one.

    python3 -I scripts/test_page.py
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pagelib  # noqa: E402

SKILL = HERE.parent
CHROME = pagelib.find_chrome()
needs_chrome = unittest.skipUnless(CHROME, pagelib.NO_BROWSER)

THREE = {
    "title": "Repeat requests are answered from the cache",
    "cover": "Repeat requests are now answered from the cache.",
    "chapters": ["A request arrives", "The cache answers", "The same thing as code"],
    "clicks": [
        {"chapter": 1, "change": "The request chip appears at the left", "caption": "One real request, kept for the whole page."},
        {"chapter": 1, "change": "The key is computed from the path", "caption": "The key is the request's path."},
        {"chapter": 2, "change": "The key glides into the cache card", "caption": "The cache is keyed by path."},
        {"chapter": 2, "change": "The matching row lights", "caption": "This row holds the stored answer."},
        {"chapter": 3, "change": "The code appears with margin numbers", "caption": "The margin numbers are the clicks above."},
    ],
}


def script(name, *args):
    return subprocess.run([sys.executable, "-I", str(HERE / name), *map(str, args)], capture_output=True, text=True)


class Lint(unittest.TestCase):
    def problems(self, **click):
        spec = json.loads(json.dumps(THREE))
        spec["clicks"][0].update(click)
        return pagelib.lint(spec)[0]

    def test_clean_list(self):
        self.assertEqual(pagelib.lint(THREE)[0], [])

    def test_fourteen_word_caption(self):
        caption = "This caption runs on for fourteen words, which is two more than we allow."
        self.assertEqual(len(pagelib.words(caption)), 14)
        self.assertIn("click 1 caption has 14 words, the limit is 12", self.problems(caption=caption))

    def test_semicolon(self):
        self.assertTrue(any("semicolon" in p for p in self.problems(caption="The key is hashed; then it is stored.")))

    def test_em_dash_and_two_sentences(self):
        self.assertTrue(any("dash" in p for p in self.problems(caption="The key — hashed once")))
        self.assertTrue(any("one sentence" in p for p in self.problems(caption="It hashes. It stores.")))

    def test_code_spans_are_not_prose(self):
        self.assertEqual(self.problems(caption="Then `a; b` runs and `x.y` is set."), [])

    def test_chapter_out_of_range_and_missing_change(self):
        self.assertTrue(any("chapter 4" in p for p in self.problems(chapter=4)))
        self.assertIn("click 1 does not say what changes (give it a 'change')", self.problems(change=""))

    def test_every_click_has_a_caption(self):
        self.assertTrue(any(p.startswith("click 1 has no caption") for p in self.problems(caption="")))

    def test_a_card_opens_its_chapter_and_takes_no_caption(self):
        spec = json.loads(json.dumps(THREE))
        spec["clicks"].insert(0, {"chapter": 1, "card": True})
        self.assertEqual(pagelib.lint(spec)[0], [])
        self.assertIn("1. A card: the chapter's title, alone on the stage.", pagelib.markdown(spec))
        spec["clicks"][0]["caption"] = "A request arrives."
        self.assertTrue(any("takes no caption" in p for p in pagelib.lint(spec)[0]))
        spec = json.loads(json.dumps(THREE))
        spec["clicks"].insert(1, {"chapter": 1, "card": True})
        self.assertIn("click 2 is a card, but it does not open chapter 1", pagelib.lint(spec)[0])

    def test_speaker_notes_are_gone(self):
        self.assertTrue(any("speaker notes are gone" in p for p in pagelib.lint(dict(THREE, notes=["Say this."]))[0]))

    def test_the_cover_is_the_answer(self):
        spec = {k: v for k, v in THREE.items() if k != "cover"}
        self.assertIn("cover must be the answer as one sentence: what is now true", pagelib.lint(spec)[0])

    def test_one_click_may_ask_a_question(self):
        ask = "How many requests do you think repeat?"
        self.assertTrue(any("asks a question" in p for p in self.problems(caption=ask)))
        self.assertEqual(self.problems(caption=ask, predict=True), [])
        spec = json.loads(json.dumps(THREE))
        for c in spec["clicks"][:2]:
            c["predict"] = True
        self.assertTrue(any("all ask for a prediction" in p for p in pagelib.lint(spec)[0]))

    def test_captions_in_the_report_voice(self):
        self.assertTrue(any("a colon in a sentence" in p for p in self.problems(caption="The catch: it misses.")))
        self.assertTrue(any("the vocabulary of an audit" in p for p in self.problems(caption="I verified the cache.")))

    def test_numbered_chapter_title(self):
        spec = dict(THREE, chapters=["1. A request arrives", *THREE["chapters"][1:]])
        self.assertTrue(any("starts with a number" in p for p in pagelib.lint(spec)[0]))

    def test_markdown_rejects_and_accepts(self):
        with tempfile.TemporaryDirectory() as tmp:
            good, bad = Path(tmp, "good.json"), Path(tmp, "bad.json")
            good.write_text(json.dumps(THREE))
            spec = json.loads(json.dumps(THREE))
            spec["clicks"][2]["caption"] = "The cache is keyed by path; nothing else matters here."
            bad.write_text(json.dumps(spec))
            ok = script("new_page.py", good, "--markdown")
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            self.assertIn("## The cache answers", ok.stdout)
            self.assertIn("   > The cache is keyed by path.", ok.stdout)
            no = script("new_page.py", bad, "--markdown")
            self.assertEqual(no.returncode, 1)
            self.assertIn("click 3 caption has a semicolon", no.stdout)
            refused = script("new_page.py", bad, Path(tmp, "out"))
            self.assertEqual(refused.returncode, 1)
            self.assertFalse(Path(tmp, "out", "page.html").exists())


class Copies(unittest.TestCase):
    def test_shipped_pages_carry_the_current_engine(self):
        for page in ("example",):
            for name in ("stage.js", "stage.css"):
                self.assertEqual((SKILL / "assets" / page / name).read_bytes(), (SKILL / "engine" / name).read_bytes(),
                                 f"assets/{page}/{name} is stale: copy engine/{name} over it")

    def test_values(self):
        run = subprocess.run([sys.executable, "-I", str(SKILL / "assets/example/values.py")], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("changed files", run.stdout)


def broken_page(tmp, objects, clicks, chapters=("One",), **extra):
    """A page directory with the engine and the given definition."""
    out = Path(tmp)
    for name in ("stage.js", "stage.css"):
        shutil.copyfile(SKILL / "engine" / name, out / name)
    definition = dict({"title": "Broken", "chapters": list(chapters), "objects": objects, "clicks": clicks}, **extra)
    (out / "page.html").write_text('<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="stage.css">'
                                   f'<body><script src="stage.js"></script><script>Stage.page({json.dumps(definition)})</script>')
    return out


def text(t, x, y, ch=None, **kw):
    o = {"piece": "text", "text": t, "states": {"a": {"x": x, "y": y}, "b": {"x": x + 300, "y": y}}, **kw}
    if ch:
        o["ch"] = ch
    return o


@needs_chrome
class Checker(unittest.TestCase):
    def check(self, out):
        run = script("check_page.py", out, "--sizes", "1440x900")
        return run.returncode, run.stdout

    def test_shipped_pages_pass_at_three_sizes(self):
        for page in ("example",):
            run = script("check_page.py", SKILL / "assets" / page)
            self.assertEqual((run.returncode, run.stdout), (0, ""), page)

    def test_starter_page_runs_and_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "clicks.json").write_text(json.dumps(THREE))
            built = script("new_page.py", Path(tmp, "clicks.json"), Path(tmp, "out"))
            self.assertEqual(built.returncode, 0, built.stderr)
            run = script("check_page.py", Path(tmp, "out"))
            self.assertEqual((run.returncode, run.stdout), (0, ""))
            self.assertIn("5 placeholders left", run.stderr)

    def test_cards_moves_aside_and_entrances_pass(self):
        """A card opens the chapter, a thing enters from a side, and an earlier thing steps back as the
        next arrives: still one change per click, with one thing lit."""
        with tempfile.TemporaryDirectory() as tmp:
            a = {"piece": "text", "text": "alpha alpha", "from": [-300, 0],
                 "states": {"a": {"x": 300, "y": 400}, "back": {"x": 80, "y": 120, "s": 0.8}}}
            out = broken_page(tmp, {"a": a, "b": text("beta beta", 600, 400)}, [
                {"chapter": 1, "card": True},
                {"chapter": 1, "object": "a", "state": "a", "caption": "Alpha comes in from the left."},
                {"chapter": 1, "object": "b", "state": "a", "caption": "Beta takes its place.", "aside": {"a": "back"}}])
            self.assertEqual(self.check(out), (0, ""))
            frames = pagelib.check_report(CHROME, out, (1440, 900))["frames"]
            self.assertEqual([f["card"] for f in frames], [True, False, False])
            self.assertTrue(frames[1]["travelled"], "it starts away and travels in")
            self.assertEqual((frames[2]["changed"], frames[2]["aside"], frames[2]["lit"]), (["b"], ["a"], ["b"]))
            self.assertEqual(frames[2]["captionPlace"], "beside")

    def test_catches_broken_pages(self):
        cases = {
            "click 2 changes nothing": (
                {"a": text("alpha", 100, 200)},
                [{"chapter": 1, "object": "a", "state": "a"}, {"chapter": 1, "object": "a", "state": "a"}]),
            "text overlaps: a \"alpha\" and b \"alpha\"": (
                {"a": text("alpha", 100, 200), "b": text("alpha", 110, 205)},
                [{"chapter": 1, "object": "a", "state": "a"}, {"chapter": 1, "object": "b", "state": "a"}]),
            "text runs outside the stage": (
                {"a": text("alpha", 1550, 200)}, [{"chapter": 1, "object": "a", "state": "a"}]),
            "click 1 has no caption": (
                {"a": text("alpha", 100, 200)}, [{"chapter": 1, "object": "a", "state": "a"}]),
            "the stage says \"the key is hashed\" and so does the caption": (
                {"a": text("the key is hashed", 100, 200)},
                [{"chapter": 1, "object": "a", "state": "a", "caption": "First the key is hashed."}]),
            "part '.nope' matches nothing": (
                {"a": text("alpha", 100, 200)}, [{"chapter": 1, "object": "a", "state": "a", "part": ".nope"}]),
            "page error: click 1: the highlight ring is gone": (
                {"a": text("alpha", 100, 200)}, [{"chapter": 1, "object": "a", "state": "a", "highlight": ".nope"}]),
            "page error: click 2 is a card, but it does not open chapter 1": (
                {"a": text("alpha", 100, 200)}, [{"chapter": 1, "object": "a", "state": "a"}, {"chapter": 1, "card": True}]),
            "page error: click 1 moves 'b' aside, but it is not on the stage yet": (
                {"a": text("alpha", 100, 200), "b": text("beta", 100, 400)},
                [{"chapter": 1, "object": "a", "state": "a", "aside": {"b": "b"}}, {"chapter": 1, "object": "b", "state": "a"}]),
            "is a clear that hides nothing": (
                {"a": text("alpha", 100, 200)},
                [{"chapter": 1, "object": "a", "state": "a"}, {"chapter": 1, "clear": True, "keep": ["a"]}]),
            "page error: click 1 names unknown object 'nope'": (
                {"a": text("alpha", 100, 200)}, [{"chapter": 1, "object": "nope", "state": "a"}]),
            "page error: tree: no row at 'x.y'": (
                {"t": {"piece": "tree", "data": {"x": 1}, "states": {"a": {"x": 100, "y": 200, "cls": ["lit:x.y"]}}}},
                [{"chapter": 1, "object": "t", "state": "a"}]),
            # Attention: size, distance, labels, clutter.
            "from the last one: the eye has to jump": (
                {"a": text("alpha alpha", 100, 160), "b": text("beta beta", 1300, 680)},
                [{"chapter": 1, "object": "a", "state": "a"}, {"chapter": 1, "object": "b", "state": "a"}]),
            "click 1 subject 'a' is 0.05% of the stage": (
                {"a": text("ok", 100, 200, size=22)}, [{"chapter": 1, "object": "a", "state": "a"}]),
            "click 1 text is too small to read: a \"alpha beta gamma\" at 14px": (
                {"a": text("alpha beta gamma", 100, 200, size=14)}, [{"chapter": 1, "object": "a", "state": "a"}]),
            "label a \"the value that the key maps to\" has more than 4 words": (
                {"a": {"piece": "chip", "label": "the value that the key maps to", "value": "42",
                       "states": {"a": {"x": 100, "y": 200}}}}, [{"chapter": 1, "object": "a", "state": "a"}]),
            "object 'b' is on the page but no click is about it": (
                {"a": text("alpha alpha", 100, 200), "b": text("beta beta", 100, 300, start="a")},
                [{"chapter": 1, "object": "a", "state": "a"}]),
            "page error: click 1 changes 'a', which is marked context": (
                {"a": text("alpha alpha", 100, 200, context=True)}, [{"chapter": 1, "object": "a", "state": "a"}]),
        }
        for expected, (objects, clicks) in cases.items():
            chapters = sorted({c["chapter"] for c in clicks})
            with self.subTest(expected), tempfile.TemporaryDirectory() as tmp:
                out = broken_page(tmp, objects, clicks, chapters=[f"Part {'abc'[i - 1]}" for i in chapters])
                code, stdout = self.check(out)
                self.assertEqual(code, 1, stdout)
                self.assertIn(expected, stdout)

    def test_one_thing_is_lit(self):
        """The subject at full ink, and everything else stepped back, the click before included."""
        with tempfile.TemporaryDirectory() as tmp:
            out = broken_page(tmp, {k: text(k * 6, 100 + i * 300, 300) for i, k in enumerate("abc")},
                              [{"chapter": 1, "object": k, "state": "a"} for k in "abc"])
            rep = pagelib.check_report(CHROME, out, (1440, 900))
            last = rep["frames"][-1]
            self.assertEqual(last["lit"], ["c"])
            dom = pagelib.run_chrome(CHROME, (1440, 900), pagelib.page_url(out, "", "3"), ["--dump-dom"]).stdout
            self.assertEqual(dom.count("opacity: 0.35"), 2, "the two older things are at 35%")

    def test_drift_from_the_approved_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = broken_page(tmp, {"a": text("alpha", 100, 200)},
                              [{"chapter": 1, "object": "a", "state": "a", "caption": "Alpha arrives."}])
            Path(out, "clicks.json").write_text(json.dumps(
                {"title": "Broken", "chapters": ["One"], "clicks": [{"chapter": 1, "change": "alpha shows", "caption": "Alpha appears."}]}))
            code, stdout = self.check(out)
            self.assertEqual(code, 1)
            self.assertIn("click 1 caption differs from the approved list", stdout)

    def test_hash_opens_finished_and_mid_freezes(self):
        """#7 opens click 7 finished; ?mid freezes part way. Read from the DOM, not a screenshot."""
        page = pagelib.page_url(SKILL / "assets/example", "", "7")
        dom = pagelib.run_chrome(CHROME, (1440, 900), page, ["--dump-dom"]).stdout
        self.assertIn('class="w-count">7/16<', dom)
        self.assertRegex(dom, r'class="w-caption near[^>]*style="left: \d+px; top: \d+px;"', "the caption sits beside its subject")
        mid = pagelib.page_url(SKILL / "assets/example", "mid=7&at=450")
        dom = pagelib.run_chrome(CHROME, (1440, 900), mid, ["--dump-dom"]).stdout
        self.assertIn('class="w-count">7/16<', dom)


class Film(unittest.TestCase):
    """film.py is walk-me-through's, copied by script/sync-engines: here it only has to run on this
    skill's engine and pages."""

    @needs_chrome
    def test_renders_the_example_as_a_video(self):
        sys.path.insert(0, str(HERE))
        import film
        if not film.find_ffmpeg():
            self.skipTest(film.NO_FFMPEG)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, "film.mp4")
            run = script("film.py", SKILL / "assets/example", "--out", out, "--until", "2", "--fps", "10")
            self.assertEqual(run.returncode, 0, run.stderr)
            probe = subprocess.run([film.find_ffmpeg(), "-hide_banner", "-i", str(out)], capture_output=True, text=True)
            self.assertIn("Video: h264", probe.stderr)
            self.assertIn("Audio: aac", probe.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=1)
