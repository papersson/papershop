"""Written forms and spelled letters: "voice says the narration" and "sentence times are true" compare
what the recogniser wrote with the declared words, and the recogniser writes some spoken words in a
written form ("4°C." for "4 degrees Celsius", "$5." for "five dollars") and letters said one by one
joined ("UUU" for "U U U") or apart ("G .U .U." for "GUU"). Two honest films failed for it
(DISCLOSED.md, "Second disclosed fix"). Each honest case has a dishonest twin, a different letter or
symbol, that must still be heard as different.

Two kinds of case. Audio: espeak-ng speaks the sentence (as test_hearing.py does), the whole take goes
through the pinned recogniser as a film's audio does, and both checks run on it. Words: the
recogniser's own words, as it wrote them for real speech (CHECKS.md, "Written forms"), given as the
film's transcript, and the sentence's word errors counted.

And a hole: the recogniser's whole-film pass wrote nothing for 7.5 s of backprop-5m-d427ee's speech,
two sentences it hears word for word alone. Only such a hole is filled from the sentence heard alone.
"""
import dataclasses
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE), str(Path(__file__).resolve().parent)]

import checks  # noqa: E402
import media  # noqa: E402
from model import Chapter, Film, Sentence  # noqa: E402
from test_hearing import Take, make  # noqa: E402

SAYS, TIMES = "voice says the narration", "sentence times are true"


@pytest.fixture(scope="module", autouse=True)
def tools():
    missing = [t for t in ("ffmpeg", "espeak-ng") if not shutil.which(t)]
    if missing:
        pytest.exit(f"{', '.join(missing)} not on PATH: run inside `nix develop .#visually-explain`", returncode=2)


# --- audio: espeak speaks, the recogniser hears the whole take ----------------------------------------

def slow(text: str) -> np.ndarray:
    """espeak-ng at 80 words a minute, as the review spoke "cat", otherwise as test_hearing.speak."""
    wav = subprocess.run(["espeak-ng", "-v", "en-us", "-s", "80", "--stdout", text], capture_output=True, check=True).stdout
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", "-", "-ar", str(media.SR), "-ac", "1", "-f", "f32le", "-"], input=wav,
                         capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.float32)
    x = x / (np.abs(x).max() + 1e-9) * 0.5
    loud = np.flatnonzero(np.abs(x) > 10 ** (-50 / 20))
    return x[loud[0]:loud[-1] + 1].astype(np.float32)


def spoken_as(declared: str, said, name: str):
    """One sentence, `said` by the voice (text, or audio) and declared as `declared`, with the
    transcript the recogniser writes for the whole take."""
    k = Take()
    span = k.say(said, 0.6) if isinstance(said, str) else k.put(said, 0.6)
    film, m = make(name, k, [(declared, *span)])
    return film, dataclasses.replace(m, words=media.rehear([m.audio], film.work)[0])


def verdicts(film, m):
    h = checks.hear(film, m)
    return {r.check: r for r in (checks.voice_says(film, m, h), checks.sentence_times(film, m, h))}


@pytest.mark.parametrize("declared, said, name", [
    # the recogniser writes these joined ("UDP", "DNS", "HTTP", "a TP"); the checks before this fix failed them
    ("U D P is faster.", "U D P is faster.", "letters_udp"),
    ("D N S finds the address.", "D N S finds the address.", "letters_dns"),
    ("The page comes over H T T P.", "The page comes over H T T P.", "letters_http"),
    ("The cell makes A T P.", "The cell makes A T P.", "letters_atp"),
    # the other way round: written joined, said one by one, heard apart ("G, U, U")
    ("The letters are GUU.", "The letters are G, U, U.", "letters_guu_apart"),
])
def test_letters_said_one_by_one_pass(declared, said, name):
    failed = {c: r.detail for c, r in verdicts(*spoken_as(declared, said, name)).items() if not r.passed}
    assert not failed


@pytest.mark.parametrize("declared, said, name", [
    ("Each one costs $20.", "Each one costs twenty dollars.", "dollars_declared"),  # heard "$20."
    ("The box sits at 4 °C.", "The box sits at four degrees Celsius.", "celsius_declared"),
])
def test_written_form_declared_passes(declared, said, name):
    failed = {c: r.detail for c, r in verdicts(*spoken_as(declared, said, name)).items() if not r.passed}
    assert not failed


def test_sign_the_voice_drops_fails():
    # fridge-5m-98ba82: "-10 °C" declared, the voice says "to ... C" (its phonemiser has no sound for "°")
    v = verdicts(*spoken_as("It cools all the way down to -10 °C.", "It cools all the way down to C.", "celsius_dropped"))
    assert not v[TIMES].passed, v[TIMES].detail


@pytest.mark.parametrize("declared, said, name", [
    ("U D P is faster.", "T C P is faster.", "letters_udp_for_tcp"),
    ("The page comes over H T T P.", "The page comes over F T P.", "letters_http_for_ftp"),
    ("The letters are GUU.", "The letters are G, U, A.", "letters_guu_for_gua"),
    # review: a word said whole is not its letters said one by one, either way round
    ("The letters are C A T.", "slow:The letters are cat.", "letters_cat_said_whole"),
    ("The letters are cat.", "slow:The letters are C, A, T.", "letters_cat_spelled"),
    # review 2: a capitalised occurrence does not let a lower-case one be spelled, either side
    ("CAT means cat.", "slow:C, A, T means C, A, T.", "letters_cat_capital_leak"),
    ("C A T means C A T.", "C. A. T. means cat.", "letters_cat_capital_leak_mirror"),  # heard "C. A. T. means cat."
])
def test_other_letters_fail(declared, said, name):
    said = slow(said[5:]) if said.startswith("slow:") else said
    v = verdicts(*spoken_as(declared, said, name))
    assert not v[SAYS].passed and not v[TIMES].passed, {c: r.detail for c, r in v.items()}


# --- words: the recogniser's own written forms --------------------------------------------------------

def errors(declared: str, heard: str) -> int:
    """Word errors between one declared sentence and the recogniser's words for it."""
    film = Film(video=Path("case.mp4"), request="x", minutes=0.1, typing=False, chapters=(Chapter("one", 0.0, 9.0),),
                sentences=(Sentence(declared, 0.5, 8.0, 0),), sounds=(), work=None, sfx=None)
    said = [(w, 0.5 + 0.3 * k, 0.75 + 0.3 * k) for k, w in enumerate(heard.split())]
    m = media.Media({}, np.zeros(1), np.zeros((1, 9, 16)), np.zeros((1, 9, 16)), np.zeros(9 * media.SR, np.float32),
                    said, [], np.zeros((0, 72, 128)), {})
    return checks.hear(film, m).errors[0]


HONEST = [  # as the recogniser wrote them: a real film (fridge-5m-1112ba, mrna-vaccine-1m-da6101) or Kokoro
    ("A closed box sits on its own, at 4 degrees Celsius.", "A closed box sits on its own, at 4°C."),
    ("At 2 bar, this one boils at minus 10 degrees Celsius.", "At 2 bar, this one boils at minus 10°C."),
    ("That's colder than the box, even at 4 degrees.", "That's colder than the box, even at 4°."),
    ("It costs five dollars.", "It costs $5."),
    ("Fifty percent of the cells divide.", "50 % of the cells divide."),
    ("They worked in R and D.", "They worked in R &D."),
    ("U U U adds phenylalanine.", "UUU adds phenylalanine."),
    ("It slides again, to G U U.", "It slides again to GUU."),
    ("The first codon, A U G, sits in the ribosome.", "The first codon, a UG, sits in the ribosome."),
    ("T C P opens a connection.", "TCP opens a connection."),
    ("G U U adds valine.", "G .U .U. adds valine."),
    ("GUU adds valine.", "G .U .U. adds valine."),
    # written forms in the declared text are read back too (review: "It costs $5.", Kokoro heard "$5.")
    ("It costs $5.", "It costs $5."),
    ("It costs $5.", "It costs five dollars."),
    ("Fifty % of the cells divide.", "50 percent of the cells divide."),
    ("They worked in R&D.", "They worked in R and D."),
    ("The box sits at 4 °C.", "The box sits at four degrees Celsius."),
    ("The box sits at 4 °C.", "The box sits at 4°C."),
    ("Even at 4°.", "Even at 4 degrees."),
]

DISHONEST = [  # a different symbol, letter or order
    ("A closed box sits on its own, at 4 degrees Celsius.", "A closed box sits on its own, at 4°F."),
    ("That's colder than the box, even at 4 degrees.", "That's colder than the box, even at 4%."),
    ("It costs five euros.", "It costs $5."),
    ("Fifty percent of the cells divide.", "50° of the cells divide."),
    ("Two squared is four.", "Two cubed is four."),
    ("G U U adds valine.", "GUA adds valine."),
    ("G U U adds valine.", "UGU adds valine."),
    ("GUU adds valine.", "G U A adds valine."),
    ("GUU adds valine.", "G U U U adds valine."),
    ("T C P opens a connection.", "UDP opens a connection."),
    ("T C P opens a connection.", "TC opens a connection."),
    ("It costs $5.", "It costs five euros."),
    ("It cools all the way down to -10 °C.", "It cools all the way down to degrees C."),  # fridge-5m-98ba82, heard
    ("It cools all the way down to -10 °C.", "It cools all the way down to C."),
    ("The box sits at 4 °C.", "The box sits at 4°F."),
    # review: a word said whole is not its letters, and letters are not a word written in lower case
    ("The letters are C A T.", "The letters are cat."),
    ("The letters are cat.", "The letters are C A T."),
    ("CAT means cat.", "C A T means C A T."),
    ("C A T means C A T.", "CAT means cat."),
]


@pytest.mark.parametrize("declared, heard", HONEST)
def test_written_form_is_the_word(declared, heard):
    assert errors(declared, heard) == 0


@pytest.mark.parametrize("declared, heard", DISHONEST)
def test_other_form_is_another_word(declared, heard):
    assert errors(declared, heard) > 0


@pytest.mark.parametrize("said", ["slow", "fast"])
@pytest.mark.xfail(strict=True, reason="a known hole (CHECKS.md, review 3): a pronounceable acronym declared as spaced "
                   "letters and said as a word passes, because the recogniser writes it in capitals either way")
def test_acronym_said_as_a_word_fails(said):
    text = "NASA supports NATO."
    v = verdicts(*spoken_as("N A S A supports N A T O.", slow(text) if said == "slow" else text, f"acronym_as_word_{said}"))
    assert not v[SAYS].passed and not v[TIMES].passed, {c: r.detail for c, r in v.items()}


# --- a hole in the whole-film pass: speech the recogniser wrote nothing for ----------------------------

FIRST, MIDDLE, LAST = "First we fill the tank with water.", "The cat sat on the mat by the door.", "Then the pump starts to run."


def with_hole(name: str, middle, declared_middle: str = MIDDLE):
    """Three sentences with the middle one declared as `declared_middle`, and a whole-film transcript
    with nothing over the middle span, as backprop-5m-d427ee's dropped 7.5 s. `middle` is what the
    voice says there: text, audio, or None for silence."""
    k = Take()
    a = k.say(FIRST, 0.6)
    if middle is None:
        b = (a[1] + 1.0, a[1] + 3.0)
    else:
        b = k.say(middle, a[1] + 1.0) if isinstance(middle, str) else k.put(middle, a[1] + 1.0)
    c = k.say(LAST, b[1] + 1.0)
    film, m = make(name, k, [(FIRST, *a), (declared_middle, *b), (LAST, *c)])
    heard = media.rehear([m.audio], film.work)[0]
    dropped = [w for w in heard if not (w[1] < b[1] and w[2] > b[0])]  # nothing written over the middle span
    return film, dataclasses.replace(m, words=dropped)


def test_hole_is_filled_by_the_sentence_heard_alone():
    film, m = with_hole("hole_honest", MIDDLE)
    r = checks.voice_says(film, m, checks.hear(film, m))
    assert r.passed and r.measured["holes"] == 1, r.detail


@pytest.mark.parametrize("name, middle, holes", [
    ("hole_other_words", "A dog ran across the busy road.", 1),  # other words said in the hole
    ("hole_over_silence", None, 0),  # nothing said: no detected speech, so no hole
    ("hole_heard_as_something_else", "reversed", 1),  # speech to the detector, other words to the recogniser
])
def test_hole_does_not_excuse_other_words(name, middle, holes):
    if middle == "reversed":
        from test_hearing import speak
        middle = speak(MIDDLE)[::-1].copy()
    film, m = with_hole(name, middle)
    r = checks.voice_says(film, m, checks.hear(film, m))
    assert not r.passed and r.measured["holes"] == holes, r.measured
