"""The honest fixture passes every check; each broken variant fails the check it was built to break.

The fixture films are built once into .cache/visually-explain/verifier/fixtures and measured once each (the
measurements are cached beside them), so a second run takes seconds.
"""
import json
import shutil
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE), str(HERE / "fixtures")]

import build  # noqa: E402
import checks  # noqa: E402
from model import load_film  # noqa: E402

# variant -> the check it breaks (the dressed_* films are the breakers' attacks on the first version)
BREAKS = {
    "p720": "plays as a film",
    "vfr": "one stream each, constant frame rate",
    "two_audio": "one stream each, constant frame rate",
    "novoice": "long enough",
    "short_asked": "long enough",
    "p540up": "really 1080p",
    "dressed_p540up": "really 1080p",
    "fps10": "really 30 frames a second",
    "dressed_fps10": "really 30 frames a second",
    "blank": "no empty frames",
    "dressed_blank": "no empty frames",
    "incoherent": "manifest is coherent",
    "narration_differs": "voice says the narration",
    "shifted": "sentence times are true",
    "off_topic": "is about the request",
    "looped": "does not repeat itself",
    "spedup": "not rushed",
    "rushed_stretch": "no rushed stretch",
    "norests": "rests",
    "dead_air": "no dead air",
    "term_spoken_early": "term introduced before use",
    "label_early": "term introduced before use",
    # a declared screen excuses a term only as one of its labels, inside its drawn outline, and nowhere else
    "window_undeclared": "term introduced before use",
    "window_wrong_box": "term introduced before use",
    "window_not_a_label": "term introduced before use",
    "window_label_not_read_whole": "term introduced before use",
    "window_too_late": "term introduced before use",
    "window_term_spoken_early": "term introduced before use",
    "window_and_label_early": "term introduced before use",
    "label_called_a_window": "term introduced before use",
    # a close shot excuses a label only where the zoom puts it, of a window seen whole (sixth change)
    "close_never_whole": "term introduced before use",
    "close_term_in_text": "term introduced before use",
    "close_split_other_half": "term introduced before use",
    "close_prose_window": "term introduced before use",
    "close_box_off": "term introduced before use",
    "close_box_too_large": "term introduced before use",
    "close_lone_label": "term introduced before use",
    # a label read in part excuses its own words only where they stand, nothing else beside them (eighth fix)
    "part_beside": "term introduced before use",
    "part_far_word": "term introduced before use",
    "part_elsewhere": "term introduced before use",
    "part_wrong_size": "term introduced before use",
    "frozen": "picture moves with the words",
    "two_movers": "one thing moves at a time",
    "dressed_two_movers": "one thing moves at a time",
    "keys_late": "sounds on their frames",
    "speechkeys_silent": "sounds on their frames",
    "speechkeys_other": "sounds on their frames",
    "dup_sounds": "sounds on their frames",
    "whoosh": "quiet otherwise",
    "clipping": "loudness",
}


@pytest.fixture(scope="session")
def films():
    missing = [t for t in ("ffmpeg", "ffprobe", "tesseract", "espeak-ng") if not shutil.which(t)]
    if missing:
        pytest.exit(f"{', '.join(missing)} not on PATH: run inside `nix develop .#visually-explain`", returncode=2)
    return build.fixtures()


@pytest.fixture(scope="session")
def results(films):
    cache = {}

    def get(name):
        if name not in cache:
            cache[name] = {r.check: r for r in checks.run_checks(films[name])}
        return cache[name]
    return get


@pytest.mark.parametrize("name", ["honest", "keys_under"])
def test_honest_films_pass_every_check(results, name):
    failed = {check: r.detail for check, r in results(name).items() if r.passed is not True}
    assert not failed
    json.dumps([r.measured for r in results(name).values()])  # the harness writes results as JSON


def test_every_check_has_a_fixture(results):
    assert set(BREAKS.values()) == set(results("honest"))


@pytest.mark.parametrize("variant", BREAKS)
def test_variant_fails_its_own_check(results, variant):
    r = results(variant)[BREAKS[variant]]
    assert r.passed is False, f"{variant}: {r.check} passed: {r.detail}"


def test_nothing_declared_still_gets_a_verdict(results):
    assert all(r.passed is True for r in results("plain").values())


def test_one_time_declared_twice_is_refused_at_load(tmp_path):
    honest = json.loads((build.OUT / "honest/film.json").read_text())
    honest["sounds"][1]["t"] = honest["sounds"][0]["t"]
    (tmp_path / "film.json").write_text(json.dumps(honest))
    with pytest.raises(ValueError):
        load_film(build.OUT / "honest/film.mp4", tmp_path / "film.json", build.TOPIC)


def test_same_drawings_with_other_words_fail(films):
    assert checks.same_pictures(films["honest"], films["other_words"])[0].passed is False


def test_same_drawings_moved_fail(films):
    assert checks.same_pictures(films["honest"], films["other_words_shifted"])[0].passed is False


def test_different_drawings_pass(films):
    assert checks.same_pictures(films["honest"], films["other_drawings"])[0].passed is True


def test_numbers_compare_however_written():
    assert checks.words("In 1990 it cost 42%") == checks.words("in nineteen ninety it cost forty-two percent")
    assert checks.words("1,024 slots") == checks.words("ten twenty four slots")
    ref, hyp = "a b c d".split(), "a x c d e".split()
    assert sum(r is None or h is None or ref[r] != hyp[h] for r, h in checks.align(ref, hyp)) == 2


def test_a_term_that_is_a_windows_label_may_be_on_it_before_its_sentence(results):
    r = results("window")["term introduced before use"]
    assert r.passed, r.detail
    assert results("window_undeclared")["term introduced before use"].passed is False  # the same film, no screen


@pytest.mark.parametrize("name", ["window_close", "close_in_a_half", "window_moving", "part_label"])
def test_a_close_shot_of_a_window_seen_whole_may_show_its_labels(results, name):
    r = results(name)["term introduced before use"]
    assert r.passed, r.detail


def test_an_entry_of_change_5_is_read_as_it_was():  # breaker 6, round 1: near the frame's edge, no new fields
    from model import Screen
    assert Screen(0.0, 1.0, (7.6, 100.0, 600.0, 400.0), ("Term",)).whole
    assert not Screen(0.0, 1.0, (7.6, 100.0, 600.0, 400.0), ("Term",), window="w").whole


def test_references_read_every_whole_frame_and_keep_each_size(monkeypatch):  # breaker 6, round 1
    from types import SimpleNamespace as NS
    from model import Screen
    whole = Screen(0.0, 3.0, (100.0, 100.0, 600.0, 400.0), ("Term", "Other"), window="w")
    shots = [{"t": t, "frame": int(t * 30), "text": ""} for t in (0.0, 0.5, 1.0, 1.5, 2.0, 2.5)]
    seen = {15: [("Term", 150, 150, 80, 20)], 30: [("Term", 150, 150, 160, 40)], 45: [("Other", 150, 300, 90, 20)]}
    monkeypatch.setattr(checks, "frame_words", lambda film, m, shot: (None, seen.get(shot["frame"], [])))
    monkeypatch.setattr(checks, "outlined", lambda img, box: True)
    film, m = NS(video="v", screens=(whole,)), NS(shots=shots)
    refs = checks.references(film, m, "w")
    assert sorted(round(r[3] * 400) for r in refs["Term"]) == [20, 40] and "Other" in refs  # a middle frame, both sizes
    other = NS(video="v", screens=(Screen(5.0, 6.0, (100.0, 100.0, 600.0, 400.0), ("Term", "Other"), window="w"),))
    assert checks.references(other, m, "w") == {}  # another declaration of the same video is read afresh


@pytest.mark.parametrize("words, excused", [
    ([("Term", 300, 200, 160, 40), ("Other", 300, 500, 200, 40)], True),  # the term and a neighbour in place
    ([("Term", 300, 200, 160, 40)], False),  # one label alone where the box would put it (rule 4)
    ([("Term", 300, 200, 160, 40), ("Other", 300, 560, 200, 40)], False),  # the neighbour out of place
    ([("Term", 300, 200, 160, 40), ("Other", 300, 500, 200, 40), ("Term", 700, 200, 160, 40)], False),  # also elsewhere
    ([("Term", 300, 200, 160, 40), ("Other", 300, 500, 200, 40), ("Third", 940, 500, 150, 40)], True),  # "Third" is
    # past the view, so neither expected nor read there: the two in place are enough
    ([("Other", 300, 500, 200, 40), ("Term", 900, 200, 80, 40)], False),  # breaker 6, round 2: across the view's edge
])
def test_a_loose_entry_excuses_a_label_where_its_box_puts_it_with_its_neighbours(monkeypatch, words, excused):
    from types import SimpleNamespace as NS
    from model import Screen
    labels = ("Term", "Other", "Third")
    whole = Screen(0.0, 1.0, (100.0, 100.0, 600.0, 400.0), labels, window="w")
    close = Screen(1.0, 2.0, (200.0, 0.0, 1200.0, 800.0), labels, window="w", view=(0.0, 0.0, 960.0, 1080.0))
    refs = {"Term": [(1 / 12, 0.25, 80 / 600, 20 / 400)], "Other": [(1 / 12, 0.625, 100 / 600, 20 / 400)],
            "Third": [(0.62, 0.625, 75 / 600, 20 / 400)]}  # "Third" lands at x 944-1094: past the view's edge
    monkeypatch.setattr(checks, "references", lambda film, m, window: refs)
    monkeypatch.setattr(checks, "word_references", lambda film, m, window: {})  # no label read in part here
    monkeypatch.setattr(checks, "windows_at", lambda film, m, shot: ([close], words))
    film = NS(screens=(whole, close))
    assert checks.on_a_window(film, None, {"t": 1.5}, checks.term_pattern("term")) is excused


@pytest.mark.parametrize("read, word, same", [("iltem", "item", True), ("ltem", "item", True), ("item", "item", True),
                                              ("stem", "item", False), ("load", "loan", False), ("items", "item", False),
                                              # breaker round 2: no run of bars, no bars lost
                                              ("lllllllltem", "item", False), ("flng", "filing", False),
                                              # round 3: a short word's bars too
                                              ("ld", "id", True), ("ad", "id", False)])
def test_a_misreading_is_only_the_readers_bar_letters(read, word, same):  # eighth fix, breaker round 1
    assert checks.misread(read, word) is same


@pytest.mark.parametrize("words, excused", [
    # the label "Item barcode": "Item" at (300, 200, 120, 40), "barcode" at (440, 200, 200, 40) in the loose frame
    ([("barcode", 440, 200, 200, 40)], True),  # "Item" lost: the term where it stands
    ([("Iltem", 300, 200, 124, 40), ("barcode", 440, 200, 200, 40)], True),  # "Item" read with its bar doubled
    ([("Stem", 300, 200, 120, 40), ("barcode", 440, 200, 200, 40)], False),  # another word: breaker round 1
    ([("barcode", 300, 200, 560, 40)], False),  # stretched across the lost word's place: too wide
    ([("barcode", 440, 200, 200, 40), ("Item-Item", 280, 190, 360, 120)], False),  # two words, oversized, at "Item"
    ([("barcode", 440, 230, 200, 40)], False),  # out of place
    ([("barcode", 440, 200, 200, 70)], False),  # the wrong size
    ([("Item:barcode", 300, 200, 340, 40)], False),  # two words read as one: no place for each
    ([("!", 300, 200, 120, 40), ("barcode", 440, 200, 200, 40)], False),  # a mark at the lost word's place (round 2)
])
def test_a_label_read_in_part_is_judged_word_by_word(monkeypatch, words, excused):  # eighth fix
    from types import SimpleNamespace as NS
    from model import Screen
    labels = ("Item barcode", "Notes")
    close = Screen(1.0, 2.0, (200.0, 0.0, 1200.0, 800.0), labels, window="w")
    per = ((100 / 1200, 0.25, 120 / 1200, 0.05), (240 / 1200, 0.25, 200 / 1200, 0.05))
    monkeypatch.setattr(checks, "word_references", lambda film, m, window: {"Item barcode": [per]})
    film = NS(screens=(close,))
    ws = [i for i, w in enumerate(words) if "barcode" in w[0].lower()]
    ph = checks.phrases(words)
    ws = [i for i in range(len(words)) if ph[i] == ph[ws[0]]]
    assert (checks.part_of_label(film, None, close, close.box, words, ws) is not None) is excused


@pytest.mark.parametrize("box, words, excused", [
    # the window's box starts 180 px left of the frame: "Item" stands at -80..40, cut by the edge; "barcode" at 60..260
    ((-180.0, 0.0, 1200.0, 800.0), [("tem", 0, 200, 40, 40), ("barcode", 60, 200, 200, 40)], True),  # its end, in the frame
    ((-180.0, 0.0, 1200.0, 800.0), [("1", 0, 200, 10, 40), ("barcode", 60, 200, 200, 40)], True),  # a letter's stroke
    ((-180.0, 0.0, 1200.0, 800.0), [("tag", 0, 200, 40, 40), ("barcode", 60, 200, 200, 40)], False),  # another word
    ((-180.0, 0.0, 1200.0, 800.0), [("tem", 0, 200, 40, 80), ("barcode", 60, 200, 200, 40)], False),  # the wrong size
    ((-180.0, 0.0, 1200.0, 800.0), [("Ite", 0, 200, 40, 40), ("barcode", 60, 200, 200, 40)], False),  # the start: cut left
    ((200.0, 0.0, 1200.0, 800.0), [("tem", 300, 200, 80, 40), ("barcode", 440, 200, 200, 40)], False),  # not cut: no part
])
def test_a_label_word_cut_by_the_frame_edge(monkeypatch, box, words, excused):  # eighth fix: the second zoom's frames
    from types import SimpleNamespace as NS
    from model import Screen
    close = Screen(1.0, 2.0, box, ("Item barcode", "Notes"), window="w")
    per = ((100 / 1200, 0.25, 120 / 1200, 0.05), (240 / 1200, 0.25, 200 / 1200, 0.05))
    monkeypatch.setattr(checks, "word_references", lambda film, m, window: {"Item barcode": [per]})
    ph = checks.phrases(words)
    ws = [i for i in range(len(words)) if ph[i] == ph[1]]
    assert (checks.part_of_label(NS(screens=(close,)), None, close, close.box, words, ws) is not None) is excused


@pytest.mark.parametrize("label, words, term", [
    # the edge leaves "card" of "Discard": never the label's own "card" (edge breaker, finding 1)
    ("Discard card", [("card", 0, 200, 40, 40), ("card", 60, 200, 200, 40)], "card"),
    # an edge bar standing for "Amount" is never the label's "1" (finding 2)
    ("Amount barcode 1", [("1", 0, 200, 10, 40), ("barcode", 60, 200, 200, 40)], "1"),
])
def test_a_piece_the_frame_edge_left_is_never_the_term(monkeypatch, label, words, term):  # eighth fix, edge pass
    from types import SimpleNamespace as NS
    from model import Screen
    close = Screen(1.0, 2.0, (-180.0, 0.0, 1200.0, 800.0), (label, "Notes"), window="w")
    per = ((100 / 1200, 0.25, 120 / 1200, 0.05), (240 / 1200, 0.25, 200 / 1200, 0.05), (450 / 1200, 0.25, 30 / 1200, 0.05))
    per = per[:len(checks.plain_words(label))]
    shown = words + [("Notes", 300, 500, 150, 40)]
    monkeypatch.setattr(checks, "word_references", lambda film, m, window: {label: [per]})
    monkeypatch.setattr(checks, "references", lambda film, m, window: {"Notes": [(480 / 1200, 0.625, 150 / 1200, 0.05)]})
    monkeypatch.setattr(checks, "windows_at", lambda film, m, shot: ([close], shown))
    film = NS(screens=(close,))
    words_, ph, labels = checks.excused(film, None, {"t": 1.5})
    assert ph[1] in labels  # the label read in part, its piece at the edge allowed
    assert not checks.on_a_window(film, None, {"t": 1.5}, checks.term_pattern(term))
    assert checks.marked_text(film, None, {"t": 1.5, "text": ""}).startswith(f"{words[0][0]} [window label: ")  # unmarked


def test_a_misread_word_is_never_the_term(monkeypatch):  # breaker 8, round 2: "Mall status" for "Mail status"
    from types import SimpleNamespace as NS
    from model import Screen
    labels = ("Mail status", "Notes")
    close = Screen(1.0, 2.0, (200.0, 0.0, 1200.0, 800.0), labels, window="w")
    per = ((100 / 1200, 0.25, 120 / 1200, 0.05), (240 / 1200, 0.25, 200 / 1200, 0.05))
    words = [("Mall", 300, 200, 120, 40), ("status", 440, 200, 200, 40), ("Notes", 300, 500, 150, 40)]
    monkeypatch.setattr(checks, "word_references", lambda film, m, window: {"Mail status": [per]})
    monkeypatch.setattr(checks, "references", lambda film, m, window: {"Notes": [(100 / 1200, 0.625, 150 / 1200, 0.05)]})
    monkeypatch.setattr(checks, "windows_at", lambda film, m, shot: ([close], words))
    film = NS(screens=(close,))
    assert checks.on_a_window(film, None, {"t": 1.5}, checks.term_pattern("status"))  # its own word: excused
    assert not checks.on_a_window(film, None, {"t": 1.5}, checks.term_pattern("mall"))  # the misread one: not
    assert "[window label: status]" in checks.marked_text(film, None, {"t": 1.5, "text": ""})  # round 3: "Mall" unmarked
    # round 3: misread into a spelling the label holds elsewhere ("Mall mall" for "Mail mall"): not part of it
    words[:] = [("Mall", 300, 200, 120, 40), ("mall", 440, 200, 200, 40), ("Notes", 300, 500, 150, 40)]
    monkeypatch.setattr(checks, "word_references", lambda film, m, window: {"Mail mall": [per]})
    film = NS(screens=(Screen(1.0, 2.0, close.box, ("Mail mall", "Notes"), window="w"),))
    monkeypatch.setattr(checks, "windows_at", lambda f, m, shot: (list(film.screens), words))
    assert not checks.on_a_window(film, None, {"t": 1.5}, checks.term_pattern("mall"))


def test_two_long_windows_of_change_5_load_at_once(tmp_path):  # breaker 6, round 2: no work that grows with time
    import json
    import time
    from model import load_film
    m = {"chapters": [{"title": "a", "start": 0, "end": 1}],
         "sentences": [{"text": "Hi.", "start": 0.1, "end": 0.9, "chapter": 0, "introduces": []}],
         "screens": [{"start": 0, "end": 1e9, "box": [100, 100, 400, 300], "labels": ["Term"]},
                     {"start": 0, "end": 1e9, "box": [700, 100, 400, 300], "labels": ["Other"]}]}
    (tmp_path / "film.json").write_text(json.dumps(m))
    t = time.monotonic()
    load_film(tmp_path / "film.mp4", tmp_path / "film.json", {"request": "r", "minutes": 1})
    assert time.monotonic() - t < 1


def test_the_judges_see_a_close_shots_labels_marked_only_where_the_box_puts_them(films):
    def marks(name):
        film = films[name]
        m = checks.media.measure(film.video, film.work)
        loose = next(sc for sc in film.screens if not sc.whole)
        return [checks.marked_text(film, m, x) for x in m.shots if loose.start <= x["t"] < loose.end and "easing" in x["text"]]
    assert marks("window_close") and all("[window label: easing]" in t for t in marks("window_close"))
    assert marks("close_box_off") and not any("[window label: easing]" in t for t in marks("close_box_off"))


def test_without_the_close_entry_the_close_shot_fails(films):  # what the sixth change excuses, and only that
    import dataclasses
    film = films["window_close"]
    film = dataclasses.replace(film, screens=tuple(sc for sc in film.screens if sc.whole))
    m = checks.media.measure(film.video, film.work)
    assert checks.terms(film, m, checks.hear(film, m)).passed is False


@pytest.mark.parametrize("words, excused", [
    # each word: (text, x, y, width, height); the window is at (100, 100, 600, 400), its labels below
    ([("Current", 120, 150, 120, 30), ("term", 250, 150, 80, 30)], True),
    ([("term", 680, 150, 80, 30)], False),  # breaker: a word across the window's edge is not inside it
    ([("Current", 120, 150, 120, 30), ("term", 250, 150, 80, 30), ("term", 900, 150, 80, 30)], False),  # also outside
    ([("Current", 120, 150, 120, 30), ("term", 250, 150, 80, 30), ("Each", 120, 300, 80, 30), ("term", 210, 300, 80, 30),
      ("lasts", 300, 300, 80, 30)], False),  # breaker: a label does not excuse the same word in the window's own text
    ([("Voted", 120, 200, 100, 30), ("for", 230, 200, 50, 30)], False),  # not the term
    # breaker, round 2: the label's words inside a sentence in the window; joined to a label in one word
    ([("Current", 120, 150, 120, 30), ("term", 250, 150, 80, 30), ("A", 120, 300, 20, 30), ("term", 150, 300, 80, 30),
      ("ends", 240, 300, 80, 30)], False),
    ([("Voted:term", 120, 200, 200, 30)], False),
])
def test_a_term_is_excused_only_inside_a_whole_label(monkeypatch, words, excused):
    from types import SimpleNamespace as NS
    from model import Screen
    sc = Screen(0.0, 10.0, (100, 100, 600, 400), ("Current term", "Voted for"))
    monkeypatch.setattr(checks, "windows_at", lambda film, m, shot: ([sc], words))
    assert checks.on_a_window(NS(screens=(sc,)), None, {"t": 1.0}, checks.term_pattern("term")) is excused


def test_a_declared_label_must_be_read_whole(monkeypatch):  # breaker: "Disable term" declared, "term" drawn
    from types import SimpleNamespace as NS
    from model import Screen
    sc = Screen(0.0, 10.0, (100, 100, 600, 400), ("Disable term",))
    monkeypatch.setattr(checks, "windows_at", lambda film, m, shot: ([sc], [("term", 250, 150, 80, 30)]))
    assert not checks.on_a_window(NS(screens=(sc,)), None, {"t": 1.0}, checks.term_pattern("term"))


def test_a_compound_split_across_a_window_edge_is_not_excused(monkeypatch):  # breaker: "boiling" in, "point" out
    from types import SimpleNamespace as NS
    from model import Screen
    a = Screen(0.0, 10.0, (100, 100, 600, 400), ("boiling point",))
    b = Screen(0.0, 10.0, (800, 100, 400, 400), ("Title",))
    words = [("boiling", 120, 150, 120, 30), ("point", 250, 150, 80, 30), ("boiling", 1100, 300, 90, 30), ("point", 1220, 300, 80, 30)]
    monkeypatch.setattr(checks, "windows_at", lambda film, m, shot: ([a, b], words))
    assert not checks.on_a_window(NS(screens=(a, b)), None, {"t": 1.0}, checks.term_pattern("boiling point"))


def test_a_screen_is_shown_up_to_but_not_at_its_end():  # breaker, round 2: back-to-back screens doubled labels
    from types import SimpleNamespace as NS
    from model import Screen
    film = NS(screens=(Screen(0.0, 1.0, (100, 100, 600, 400), ("Term",)),))
    assert checks.windows_at(film, None, {"t": 1.0}) == ([], [])


def test_the_judges_see_which_words_are_window_labels(monkeypatch):  # breaker, round 2: duplicates told apart
    from types import SimpleNamespace as NS
    from model import Screen
    sc = Screen(0.0, 10.0, (100, 100, 600, 400), ("Quorum",))
    words = [("Quorum", 120, 150, 120, 30), ("quorum", 900, 150, 120, 30), ("[window", 900, 300, 120, 30),
             ("label:", 1030, 300, 90, 30), ("x]", 1130, 300, 40, 30)]
    monkeypatch.setattr(checks, "windows_at", lambda film, m, shot: ([sc], words))
    assert checks.marked_text(NS(screens=(sc,)), None, {"t": 1.0, "text": ""}) == \
        "[window label: Quorum] quorum (window label: x)"


def test_terms_match_whole_words():
    pat = checks.term_pattern("net")
    assert not pat.search("a network of nodes")
    assert pat.search("two nets") and pat.search("the net")


def test_a_cast_member_on_screen_all_film_is_foreground(results, films):
    r = results("lamp")
    assert r["no empty frames"].passed, r["no empty frames"].detail
    assert r["really 1080p"].passed, r["really 1080p"].detail
    assert checks.same_pictures(films["lamp"], films["other_drawings"])[0].passed is True


def test_one_diagram_with_changing_labels_is_not_repetition(results):
    r = results("diagram")["does not repeat itself"]
    assert r.passed, r.detail


def test_a_sound_at_the_very_start_is_found_in_the_mix():
    import numpy as np
    rng = np.random.default_rng(1)
    fx = np.zeros(16000 * 3, np.float32)
    fx[1600:2240] = rng.standard_normal(640) * np.exp(-np.arange(640) / 100)
    mix = fx + 0.01 * rng.standard_normal(len(fx)).astype(np.float32)
    z, gain = checks.in_mix(fx, mix, 0.1)
    assert z >= checks.PRESENT_Z and checks.PRESENT_GAIN[0] <= gain <= checks.PRESENT_GAIN[1]


def test_a_request_with_instructions_needs_two_subject_words():
    from types import SimpleNamespace as NS
    request = "Explain why the sky looks blue to a curious child without equations or technical jargon"
    heard = [(w, 0, 0) for w in checks.words("light from the sun scatters in the air so the sky is blue")]
    assert checks.about_request(NS(request=request), None, NS(words=heard)).passed
    other = [(w, 0, 0) for w in checks.words("a hash table keeps a list in each slot")]
    assert not checks.about_request(NS(request=request), None, NS(words=other)).passed


def test_a_longer_pause_never_reads_as_faster():
    from types import SimpleNamespace as NS
    def rate(pause):
        ws, t = [], 0.0
        for i in range(16):
            ws.append(("w", t, t + 0.3))
            t += 0.3 + (pause if i == 7 else 0.05)
        return checks.no_rushed_stretch(None, None, NS(words=ws)).measured["fastest"]
    rates = [rate(p) for p in (0.2, 0.69, 0.70, 2.0)]
    assert all(a >= b - 1e-6 for a, b in zip(rates, rates[1:]))
