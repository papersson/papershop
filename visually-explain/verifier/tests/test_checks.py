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
