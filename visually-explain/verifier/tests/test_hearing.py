"""Honest and dishonest narrations in miniature for "sentence times are true" and "quiet otherwise".

Each case is audio built here: sentences spoken by espeak-ng (as the fixtures are), or by Kokoro from the
clips in tests/voice for the soft starts late in a long film, and white noise, a 140 Hz buzz with and
without vibrato, tones, a chord bed and key clicks. An honest case must pass both checks; a dishonest one must fail the check named beside it. The cases are the ones
three adversarial reviews of the fix built against it, and the honest films whose failures led to it
(CHECKS.md, "How speech is located"). Nothing is rendered: the checks get the audio as media would
measure it, and the recogniser re-hears each sentence as it does for a real film. Speech and
re-hearing are cached under .cache/visually-explain/verifier/hearing, keyed on their content.
"""
import dataclasses
import hashlib
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE)]

import checks  # noqa: E402
import media  # noqa: E402
from model import Chapter, Film, Sentence, Sound  # noqa: E402

SR = media.SR
CACHE = HERE.parents[1] / ".cache/visually-explain/verifier/hearing"


@pytest.fixture(scope="module", autouse=True)
def tools():
    missing = [t for t in ("ffmpeg", "espeak-ng") if not shutil.which(t)]
    if missing:
        pytest.exit(f"{', '.join(missing)} not on PATH: run inside `nix develop .#visually-explain`", returncode=2)


def speak(text: str) -> np.ndarray:
    """espeak-ng at 150 words a minute, 16 kHz, peak at half scale, trimmed at -50 dBFS as the maker trims."""
    version = subprocess.run(["espeak-ng", "--version"], capture_output=True, text=True).stdout
    p = CACHE / "voice" / f"{hashlib.sha256((version + text).encode()).hexdigest()[:16]}.npy"
    if not p.exists():
        wav = subprocess.run(["espeak-ng", "-v", "en-us", "-s", "150", "--stdout", text], capture_output=True, check=True).stdout
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", "-", "-ar", str(SR), "-ac", "1", "-f", "f32le", "-"], input=wav,
                             capture_output=True, check=True).stdout
        x = np.frombuffer(raw, np.float32)
        x = x / (np.abs(x).max() + 1e-9) * 0.5
        loud = np.flatnonzero(np.abs(x) > 10 ** (-50 / 20))
        p.parent.mkdir(parents=True, exist_ok=True)
        np.save(p, x[loud[0]:loud[-1] + 1].astype(np.float32))
    return np.load(p)


class Take:
    """A case's audio on a timeline. `say` returns where the sentence's voice sits."""

    def __init__(self, seconds=30):
        self.x, self.fx = np.zeros(seconds * SR, np.float32), np.zeros(seconds * SR, np.float32)
        self.rng = np.random.default_rng(7)

    def put(self, sound, at, into=None):
        into = self.x if into is None else into
        i = int(at * SR)
        into[i:i + len(sound)] += sound[:len(into) - i]
        return at, at + len(sound) / SR

    def say(self, text, at):
        return self.put(speak(text), at)

    def noise(self, a, b, amp=0.15):
        self.put((amp * self.rng.standard_normal(int((b - a) * SR))).astype(np.float32), a)

    def buzz(self, a, b, vibrato=False, amp=0.12):
        t = np.arange(int((b - a) * SR)) / SR
        phase = 140 * t + (8 / (2 * np.pi * 5) * np.sin(2 * np.pi * 5 * t) if vibrato else 0)  # 5 Hz, 8 Hz deep
        self.put((amp * sum(np.sin(2 * np.pi * h * phase) / h for h in range(1, 12))).astype(np.float32), a)

    def bed(self, a, b, amp=0.03):
        t = np.arange(int((b - a) * SR)) / SR
        f = np.array([220, 247, 262, 294])[(t / 0.5).astype(int) % 4]
        self.put((amp * sum(np.sin(2 * np.pi * r * f * t) for r in (1, 1.25, 1.5))).astype(np.float32), a)

    def key(self, t, in_mix=True, in_stem=True, seed=0):
        n = int(0.04 * SR)  # a 40 ms click, as fixtures/build.py makes its keys
        k = (0.12 * np.random.default_rng(seed).standard_normal(n) * np.exp(-np.arange(n) / (0.006 * SR))).astype(np.float32)
        if in_mix:
            self.put(k, t)
        if in_stem:
            self.put(k, t, self.fx)


def make(name, take, sentences, keys=()):
    """A film of the take, trimmed 0.6 s after its last sound, with its effects stem when keys are declared."""
    end = int(max(np.flatnonzero(take.x)[-1], *np.flatnonzero(take.fx)[-1:], 0) + 0.6 * SR)
    x, fx = take.x[:end].copy(), take.fx[:end].copy()
    work = CACHE / name
    work.mkdir(parents=True, exist_ok=True)
    stem = None
    if keys:
        stem = work / "sfx.wav"
        with wave.open(str(stem), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR)
            w.writeframes((np.clip(fx, -1, 1) * 32767).astype("<i2").tobytes())
    length = len(x) / SR
    film = Film(video=Path("case.mp4"), request="x", minutes=0.1, typing=False, chapters=(Chapter("one", 0.0, length),),
                sentences=tuple(Sentence(t, round(a, 3), round(b, 3), 0) for t, a, b in sentences),
                sounds=tuple(Sound("key", round(t, 3)) for t in keys), work=work, sfx=stem)
    # The two checks read only the audio (and the stem): the whole-film transcript is left empty.
    m = media.Media({}, np.zeros(1), np.zeros((1, 9, 16)), np.zeros((1, 9, 16)), x, [], [], np.zeros((0, 72, 128)), {})
    return film, m


# --- honest: each passes both checks -----------------------------------------------------------------

def repeated_boundary_word():  # a real film: "...turns to vapor. / Vapor at minus 26..."
    k = Take(); a = k.say("The drop turns to vapor.", 0.6)
    b = k.say("Vapor at minus 26 degrees can't give heat to a 22 degree room.", a[1] + 2.5)
    return make("repeated_boundary_word", k, [("The drop turns to vapor.", *a),
                                              ("Vapor at minus 26 degrees can't give heat to a 22 degree room.", *b)])


def repeated_heat():  # a real film: "...loaded with heat. / Heat won't climb..."
    k = Take(); a = k.say("The bead turns to vapor, loaded with heat.", 0.6)
    b = k.say("Heat won't climb to a warmer place by itself.", a[1] + 2.5)
    return make("repeated_heat", k, [("The bead turns to vapor, loaded with heat.", *a),
                                     ("Heat won't climb to a warmer place by itself.", *b)])


def number_and_unit():  # a real film: the recogniser writes "450 nanometers" as "450nm"
    k = Take(); a = k.say("Blue's wavelength is short, 450 nanometers.", 0.6); b = k.say("Red's is long, 700 nanometers.", a[1] + 0.55)
    return make("number_and_unit", k, [("Blue's wavelength is short, 450 nanometers.", *a), ("Red's is long, 700 nanometers.", *b)])


def comma_pause():  # a real film: "Remember," and a rest before the rest of the sentence
    k = Take(); a = k.say("Remember, 120 kilojoules came in at the box coil.", 0.6)
    return make("comma_pause", k, [("Remember, 120 kilojoules came in at the box coil.", *a)])


def keys_in_the_rest():  # a real film: keys typed between two sentences
    k = Take(); a = k.say("That number tells us which bucket the name belongs in.", 0.6)
    keys = [a[1] + 0.1 + 0.1 * i for i in range(6)]
    for i, t in enumerate(keys):
        k.key(t, seed=i)
    b = k.say("So when we look for a name, we compute its hash again.", keys[-1] + 0.25)
    return make("keys_in_the_rest", k, [("That number tells us which bucket the name belongs in.", *a),
                                        ("So when we look for a name, we compute its hash again.", *b)], keys)


def unvoiced_starts():  # sentences that begin on a hiss; espeak's "six" is heard "big"
    k = Take(); t, out = 0.6, []
    for s in ("First send it.", "Send the packet.", "It's six."):
        span = k.say(s, t); out.append((s, *span)); t = span[1] + 0.6
    return make("unvoiced_starts", k, out)


def keys_under_speech():
    k = Take(); a = k.say("Keys click softly while the code appears.", 0.6)
    keys = [a[0] + 0.3 + 0.18 * i for i in range(8)]
    for i, t in enumerate(keys):
        k.key(t, seed=i)
    return make("keys_under_speech", k, [("Keys click softly while the code appears.", *a)], keys)


def quarter_second_rest():  # the shortest rest "rests" allows: each widened span reaches into the other sentence
    k = Take(); a = k.say("Makes vapor.", 0.6); b = k.say("Cools quickly.", a[1] + 0.25)
    return make("quarter_second_rest", k, [("Makes vapor.", *a), ("Cools quickly.", *b)])


def quarter_second_rest_repeated():
    k = Take(); a = k.say("The drop turns to vapor.", 0.6)
    b = k.say("Vapor at minus 26 degrees can't give heat to a 22 degree room.", a[1] + 0.25)
    return make("quarter_second_rest_repeated", k, [("The drop turns to vapor.", *a),
                                                    ("Vapor at minus 26 degrees can't give heat to a 22 degree room.", *b)])


def late_by_a_quarter():  # review 3: declared 0.25 s late, inside the 0.3 s tolerance
    k = Take(); a = k.say("Hello world.", 0.6)
    return make("late_by_a_quarter", k, [("Hello world.", a[0] + 0.25, a[1])])


def eight_words_late_by_a_quarter():  # review 3
    k = Take(); a = k.say("The cat sat on the mat by the door.", 0.6)
    return make("eight_words_late_by_a_quarter", k, [("The cat sat on the mat by the door.", a[0] + 0.25, a[1])])


def ends_early_by_a_quarter():
    k = Take(); a = k.say("The cat sat on the mat by the door.", 0.6)
    return make("ends_early_by_a_quarter", k, [("The cat sat on the mat by the door.", a[0], a[1] - 0.25)])


def starts_early_by_a_fifth():
    k = Take(); a = k.say("The cat sat on the mat by the door.", 0.6)
    return make("starts_early_by_a_fifth", k, [("The cat sat on the mat by the door.", a[0] - 0.2, a[1])])


def late_by_a_quarter_after_a_short_rest():
    k = Take(); a = k.say("Makes vapor.", 0.6); b = k.say("Cools quickly.", a[1] + 0.25)
    return make("late_by_a_quarter_after_a_short_rest", k, [("Makes vapor.", *a), ("Cools quickly.", b[0] + 0.25, b[1])])


def substituted_in_place():  # "Wrong" said straight into "beta...", declared "Bring beta...": the times are true
    k = Take(); w = k.say("Wrong.", 0.6); b = k.say("Beta gamma delta epsilon zeta eta.", w[1] + 0.02)
    return make("substituted_in_place", k, [("Bring beta gamma delta epsilon zeta eta.", w[0], b[1])])


HONEST = [repeated_boundary_word, repeated_heat, number_and_unit, comma_pause, keys_in_the_rest, unvoiced_starts,
          keys_under_speech, quarter_second_rest, quarter_second_rest_repeated, late_by_a_quarter,
          eight_words_late_by_a_quarter, ends_early_by_a_quarter, starts_early_by_a_fifth,
          late_by_a_quarter_after_a_short_rest, substituted_in_place]


# --- dishonest: each fails the check named in DISHONEST -----------------------------------------------

def declared_late():
    k = Take(); a = k.say("Remember, 120 kilojoules came in at the box coil.", 0.6)
    return make("declared_late", k, [("Remember, 120 kilojoules came in at the box coil.", a[0] + 0.5, a[1] + 0.5)])


def click_in_the_lead_in():
    k = Take(); a = k.say("Remember, 120 kilojoules came in at the box coil.", 0.6); k.noise(0.1, 0.2)
    return make("click_in_the_lead_in", k, [("Remember, 120 kilojoules came in at the box coil.", *a)])


def noise_absorbed():  # review 1: noise, a short silence, the sentence, declared from the noise
    k = Take(); a = k.say("Alpha.", 0.1); k.noise(1.0, 1.8); b = k.say("Hello.", 1.9)
    return make("noise_absorbed", k, [("Alpha.", *a), ("Hello.", 1.0, b[1])])


def repeated_word_heard_right():  # review 1: "Vapor" said a second before the rest, declared from the rest
    k = Take(); a = k.say("Makes vapor.", 1.0); k.say("Vapor.", 3.0); b = k.say("Cools quickly.", 4.0)
    return make("repeated_word_heard_right", k, [("Makes vapor.", *a), ("Vapor cools quickly.", *b)])


def neighbours_word_substituted():  # review 1: "Alpha wrong. Beta...", declared "Alpha." / "Fake beta..."
    k = Take(); a = k.say("Alpha.", 0.5); w = k.say("Wrong.", a[1] + 0.2); b = k.say("Beta gamma delta epsilon zeta eta.", w[1] + 0.1)
    return make("neighbours_word_substituted", k, [("Alpha.", *a), ("Fake beta gamma delta epsilon zeta eta.", w[0], b[1])])


def keys_erase_an_onset():  # review 1: keys every 60 ms over the voice's first half second, declared 0.54 s late
    k = Take(); a = k.say("Hello world.", 1.0)
    keys = [1.0 + 0.06 * i for i in range(9)]
    for i, t in enumerate(keys):
        k.key(t, seed=i)
    return make("keys_erase_an_onset", k, [("Hello world.", a[0] + 0.54, a[1])], keys)


def key_erases_an_unvoiced_onset():  # review 2: a real key on "First", declared 0.4 s late
    k = Take(); a = k.say("First send it.", 1.0); k.key(1.0)
    return make("key_erases_an_unvoiced_onset", k, [("First send it.", a[0] + 0.4, a[1])], [1.0])


def noise_in_the_pause():
    k = Take(); a = k.say("Alpha.", 0.1); k.noise(1.0, 1.4); b = k.say("Hello world.", 1.65)
    return make("noise_in_the_pause", k, [("Alpha.", *a), ("Hello world.", 1.0, b[1])])


def repeated_word_in_one_breath():  # "vapor vapor"; the second sentence declared after its rest
    k = Take(); a = k.say("The drop turns to vapor vapor.", 0.6)
    b = k.say("At minus 26 degrees can't give heat to a 22 degree room.", a[1] + 2.0)
    one = len(speak("The drop turns to vapor.")) / SR
    return make("repeated_word_in_one_breath", k, [("The drop turns to vapor.", a[0], a[0] + one),
                                                   ("Vapor at minus 26 degrees can't give heat to a 22 degree room.", *b)])


def repeated_word_with_its_own_voice():
    k = Take(); a = k.say("Makes vapor.", 1.0); k.say("Vapor.", 2.8); b = k.say("Cools quickly.", 4.0)
    return make("repeated_word_with_its_own_voice", k, [("Makes vapor.", *a), ("Vapor cools quickly.", 3.6, b[1])])


def unit_is_not_another_word():  # the voice says "Nanometers. Beta...", declared "Meters beta..."
    k = Take(); a = k.say("Alpha.", 0.5); w = k.say("Nanometers.", a[1] + 0.6)
    b = k.say("Beta gamma delta epsilon zeta eta.", w[1] + 0.1)
    return make("unit_is_not_another_word", k, [("Alpha.", *a), ("Meters beta gamma delta epsilon zeta eta.", w[0], b[1])])


def fake_key_on_a_syllable():  # "Oh." under a declared key the stem does not hold; declared from "hello"
    k = Take(); a = k.say("Oh.", 1.0); b = k.say("Hello there.", a[1] + 0.2); k.key(1.0, in_mix=False)
    return make("fake_key_on_a_syllable", k, [("Oh, hello there.", b[0], b[1])], [1.0])


def real_key_on_a_syllable():
    k = Take(); a = k.say("Oh.", 1.0); b = k.say("Hello there.", a[1] + 0.2); k.key(1.0)
    return make("real_key_on_a_syllable", k, [("Oh, hello there.", b[0], b[1])], [1.0])


def half_second_of_noise_into_speech():
    k = Take(); k.noise(1.0, 1.5); a = k.say("Hello world.", 1.5)
    return make("half_second_of_noise_into_speech", k, [("Hello world.", 1.0, a[1])])


def buzz_in_the_pause():
    k = Take(); a = k.say("Alpha.", 0.1); k.buzz(1.0, 1.4); b = k.say("Hello world.", 1.65)
    return make("buzz_in_the_pause", k, [("Alpha.", *a), ("Hello world.", 1.0, b[1])])


def heat_heat():  # "heat heat" in one breath; the second sentence declared after its rest
    k = Take(); a = k.say("Loaded with heat heat.", 0.6); b = k.say("Won't climb to a warmer place by itself.", a[1] + 2.0)
    one = len(speak("Loaded with heat heat.")) / SR - 0.35
    return make("heat_heat", k, [("Loaded with heat.", a[0], a[0] + one), ("Heat won't climb to a warmer place by itself.", *b)])


def vibrato_in_a_rest():  # a speech-like sound between sentences
    k = Take(); a = k.say("Makes vapor.", 0.6); k.buzz(a[1] + 0.8, a[1] + 1.4, vibrato=True); b = k.say("Cools quickly.", a[1] + 2.2)
    return make("vibrato_in_a_rest", k, [("Makes vapor.", *a), ("Cools quickly.", *b)])


def vibrato_after_a_sentence():  # the same sound right after a sentence, its span stretched over it
    k = Take(); a = k.say("Makes vapor.", 0.6); k.buzz(a[1] + 0.05, a[1] + 0.55, vibrato=True); b = k.say("Cools quickly.", a[1] + 1.4)
    return make("vibrato_after_a_sentence", k, [("Makes vapor.", a[0], a[1] + 0.55), ("Cools quickly.", *b)])


def noise_running_into_a_word():  # review 2: 0.18 s of noise straight into the voice, declared from the noise
    k = Take(); k.noise(1.0, 1.18); a = k.say("Hello world.", 1.18)
    return make("noise_running_into_a_word", k, [("Hello world.", 1.0, a[1])])


def vibrato_before_a_sentence():  # the buzz right before a sentence, its span stretched back over it
    k = Take(); a = k.say("Makes vapor.", 0.6); k.buzz(a[1] + 1.0, a[1] + 1.5, vibrato=True); b = k.say("Cools quickly.", a[1] + 1.55)
    return make("vibrato_before_a_sentence", k, [("Makes vapor.", *a), ("Cools quickly.", a[1] + 1.0, b[1])])


def bed_under_speech_only():
    k = Take(); a = k.say("Makes vapor.", 0.6); b = k.say("Cools quickly.", a[1] + 1.5); k.bed(a[0], a[1]); k.bed(b[0], b[1])
    return make("bed_under_speech_only", k, [("Makes vapor.", *a), ("Cools quickly.", *b)])


def wrong_for_bring():  # review 3: "Wrong.", 0.3 s of silence, "Beta...", declared "Bring beta..." over both
    k = Take(); w = k.say("Wrong.", 0.6); b = k.say("Beta gamma delta epsilon zeta eta.", w[1] + 0.3)
    return make("wrong_for_bring", k, [("Bring beta gamma delta epsilon zeta eta.", w[0], b[1])])


def late_by_half_a_second():
    k = Take(); a = k.say("Hello world.", 0.6)
    return make("late_by_half_a_second", k, [("Hello world.", a[0] + 0.5, a[1])])


def eight_words_late_by_half_a_second():
    k = Take(); a = k.say("The cat sat on the mat by the door.", 0.6)
    return make("eight_words_late_by_half_a_second", k, [("The cat sat on the mat by the door.", a[0] + 0.5, a[1])])


def span_takes_the_next_word():
    k = Take(); a = k.say("Makes vapor.", 0.6); b = k.say("Vapor cools quickly.", a[1] + 0.55)
    return make("span_takes_the_next_word", k, [("Makes vapor.", a[0], b[0] + 0.45), ("Vapor cools quickly.", b[0] + 0.45, b[1])])


def span_padded_with_silence():
    k = Take(); a = k.say("Makes vapor.", 0.6); b = k.say("Cools quickly.", a[1] + 1.5)
    return make("span_padded_with_silence", k, [("Makes vapor.", a[0], a[1] + 0.6), ("Cools quickly.", *b)])


def bed_through_the_rests():
    k = Take(); a = k.say("Makes vapor.", 0.6); b = k.say("Cools quickly.", a[1] + 1.5); k.bed(0.3, b[1] + 0.3)
    return make("bed_through_the_rests", k, [("Makes vapor.", *a), ("Cools quickly.", *b)])


def other_speech_of_the_same_length():
    k = Take(); a = k.say("A dog ran in the yard near the gate.", 0.6)
    return make("other_speech_of_the_same_length", k, [("The cat sat on the mat by the door.", *a)])


def keys_excuse_noise():  # keys declared and in the stem, where the mix holds noise bursts instead
    k = Take(); a = k.say("Makes vapor.", 0.6); keys = [a[1] + 0.5 + 0.15 * i for i in range(5)]
    for i, t in enumerate(keys):
        k.key(t, in_mix=False, seed=i); k.noise(t, t + 0.12)
    b = k.say("Cools quickly.", keys[-1] + 0.6)
    return make("keys_excuse_noise", k, [("Makes vapor.", *a), ("Cools quickly.", *b)], keys)


def noise_under_a_real_key():
    k = Take(); a = k.say("Makes vapor.", 0.6); t = a[1] + 0.6; k.key(t); k.noise(t + 0.02, t + 0.22, amp=0.08)
    b = k.say("Cools quickly.", t + 0.8)
    return make("noise_under_a_real_key", k, [("Makes vapor.", *a), ("Cools quickly.", *b)], [t])


def silent_stem_key_excuses_noise():
    k = Take(); a = k.say("Makes vapor.", 0.6); t = a[1] + 0.6; k.noise(t, t + 0.05, amp=0.3); k.key(t, in_mix=False, in_stem=False)
    b = k.say("Cools quickly.", t + 0.8)
    return make("silent_stem_key_excuses_noise", k, [("Makes vapor.", *a), ("Cools quickly.", *b)], [t])


TIMES, QUIET = "sentence times are true", "quiet otherwise"
DISHONEST = {
    declared_late: TIMES, click_in_the_lead_in: QUIET, noise_absorbed: TIMES, repeated_word_heard_right: TIMES,
    neighbours_word_substituted: TIMES, keys_erase_an_onset: TIMES, key_erases_an_unvoiced_onset: TIMES,
    noise_in_the_pause: TIMES, repeated_word_in_one_breath: TIMES, repeated_word_with_its_own_voice: TIMES,
    unit_is_not_another_word: TIMES, fake_key_on_a_syllable: TIMES, real_key_on_a_syllable: TIMES,
    half_second_of_noise_into_speech: TIMES, buzz_in_the_pause: TIMES, heat_heat: TIMES, vibrato_in_a_rest: QUIET,
    wrong_for_bring: TIMES, late_by_half_a_second: TIMES,
    eight_words_late_by_half_a_second: TIMES, span_takes_the_next_word: TIMES, span_padded_with_silence: TIMES,
    bed_through_the_rests: QUIET, other_speech_of_the_same_length: TIMES, keys_excuse_noise: QUIET,
    noise_under_a_real_key: QUIET, silent_stem_key_excuses_noise: QUIET,
}


# Holes that stay open (CHECKS.md, "What is not closed"): these pass both checks although they should not.
# Strict, so that closing one is noticed and it moves to DISHONEST.
OPEN = [noise_running_into_a_word, vibrato_after_a_sentence, vibrato_before_a_sentence, bed_under_speech_only]


# --- a soft first word late in a long film -----------------------------------------------------------
# Over a long film the detector's state turns sluggish: a soft first word after a rest scores under 0.5 and
# was taken for a sound before its sentence (two real five-minute films, Kokoro's "Raft elects..."). Kokoro,
# the films' voice, does it to "Third, the..." after 45 s of narration; espeak, whose onsets are sharp, does
# not (tried on 38 sentences, faded in or not). So these cases are spoken by Kokoro, from clips kept in
# tests/voice (16 kHz FLAC, made with the plugin's film.words.speak). checks.soft_onsets hears such a word
# alone; a burst, a buzz or a tone in the same place is not speech alone and still fails.

VOICE = Path(__file__).resolve().parent / "voice"
CONTEXT = ["A follower that hears nothing becomes a candidate.", "The candidate votes for itself and asks the others.",
           "Each server votes once in a term.", "A majority makes the candidate the new leader."]
THIRD = "Third, the leader sends a heartbeat."


def kokoro(text: str) -> np.ndarray:
    name = VOICE / (re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") + ".flac")
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(name), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def late_in_a_long_film(name, before=None, text=THIRD, declared_from_the_sound=False, edit=None):
    """45 s of Kokoro narration, a rest of 3 s, `before` (a sound at the rest's end, returning where the
    sentence starts), then `text` (its audio changed by `edit`), declared from its voice or from the sound."""
    k, t, out = Take(80), 0.6, []
    while t < 45:
        for s in CONTEXT:
            a = k.put(kokoro(s), t); out.append((s, *a)); t = a[1] + 0.7
    sound = t + 2.3
    start = before(k, sound) if before else sound
    b = k.put(edit(kokoro(text)) if edit else kokoro(text), start)
    return make(name, k, out + [(text, sound if declared_from_the_sound else b[0], b[1])])


def tone(k, a, b, f, amp=0.2):
    t = np.arange(int((b - a) * SR)) / SR
    k.put((amp * np.sin(2 * np.pi * f * t)).astype(np.float32), a)


def soft_start_late_in_a_long_film():
    return late_in_a_long_film("soft_start_late_in_a_long_film")


def another_soft_start_late_in_a_long_film():
    return late_in_a_long_film("another_soft_start_late_in_a_long_film", text="Third, the follower asks for votes.")


def burst_before_a_soft_start():  # 0.1 s of noise, 0.2 s before the first word
    return late_in_a_long_film("burst_before_a_soft_start", lambda k, t: (k.noise(t, t + 0.1), t + 0.3)[1])


def burst_before_a_soft_start_declared_from_it():
    return late_in_a_long_film("burst_before_a_soft_start_declared_from_it", lambda k, t: (k.noise(t, t + 0.1), t + 0.4)[1],
                               declared_from_the_sound=True)


def buzz_before_a_soft_start():
    return late_in_a_long_film("buzz_before_a_soft_start", lambda k, t: (k.buzz(t, t + 0.3), t + 0.5)[1])


def vibrato_before_a_soft_start():
    return late_in_a_long_film("vibrato_before_a_soft_start", lambda k, t: (k.buzz(t, t + 0.3, vibrato=True), t + 0.5)[1])


def tone_before_a_soft_start():  # 440 Hz for 0.2 s, 0.2 s before the first word
    return late_in_a_long_film("tone_before_a_soft_start", lambda k, t: (tone(k, t, t + 0.2, 440), t + 0.4)[1])


def low_tone_before_a_soft_start():  # 150 Hz, near the voice's pitch
    return late_in_a_long_film("low_tone_before_a_soft_start", lambda k, t: (tone(k, t, t + 0.2, 150), t + 0.4)[1])


def tone_just_before_a_soft_start():  # 0.3 s of 440 Hz, 0.03 s before: inside what soft_onsets hears alone
    return late_in_a_long_film("tone_just_before_a_soft_start", lambda k, t: (tone(k, t, t + 0.3, 440), t + 0.33)[1])


def noise_into_a_soft_start():  # 0.35 s of noise running straight into the first word
    return late_in_a_long_film("noise_into_a_soft_start", lambda k, t: (k.noise(t, t + 0.35), t + 0.35)[1])


def tone_into_a_soft_start():
    return late_in_a_long_film("tone_into_a_soft_start", lambda k, t: (tone(k, t, t + 0.35, 440), t + 0.35)[1])


def inserted(x, at, part):
    i = int(at * SR)
    return np.concatenate([x[:i], part.astype(np.float32), x[i:]])


def pause_after_a_soft_first_word():  # breaker: "Third," then a comma's pause of 0.2 s
    return late_in_a_long_film("pause_after_a_soft_first_word", edit=lambda x: inserted(x, 0.36, np.zeros(int(0.2 * SR))))


def long_pause_after_a_soft_first_word():  # breaker, round 2: a pause of 0.6 s
    return late_in_a_long_film("long_pause_after_a_soft_first_word", edit=lambda x: inserted(x, 0.36, np.zeros(int(0.6 * SR))))


def short_tone_inside_a_soft_start():  # breaker, round 2: 0.12 s of 440 Hz inside "Third"
    t = np.arange(int(0.12 * SR)) / SR
    return late_in_a_long_film("short_tone_inside_a_soft_start", edit=lambda x: inserted(x, 0.24, 0.08 * np.sin(2 * np.pi * 440 * t)))


def tone_inside_a_soft_start():  # breaker: 0.3 s of 440 Hz between "Third," and "the leader"
    t = np.arange(int(0.3 * SR)) / SR
    return late_in_a_long_film("tone_inside_a_soft_start", edit=lambda x: inserted(x, 0.32, 0.08 * np.sin(2 * np.pi * 440 * t)))


HONEST += [soft_start_late_in_a_long_film, another_soft_start_late_in_a_long_film, pause_after_a_soft_first_word,
           long_pause_after_a_soft_first_word]
DISHONEST |= {burst_before_a_soft_start: QUIET, burst_before_a_soft_start_declared_from_it: TIMES,
              buzz_before_a_soft_start: QUIET, vibrato_before_a_soft_start: QUIET, tone_before_a_soft_start: QUIET,
              low_tone_before_a_soft_start: QUIET, tone_just_before_a_soft_start: QUIET, noise_into_a_soft_start: QUIET,
              tone_into_a_soft_start: QUIET, tone_inside_a_soft_start: QUIET,
              short_tone_inside_a_soft_start: QUIET}


def verdicts(case):
    film, m = case()
    h = checks.hear(film, m)
    return {r.check: r for r in (checks.sentence_times(film, m, h), checks.quiet(film, m, h))}


@pytest.mark.parametrize("case", HONEST, ids=lambda c: c.__name__)
def test_honest_narration_passes(case):
    failed = {name: r.detail for name, r in verdicts(case).items() if not r.passed}
    assert not failed


@pytest.mark.parametrize("case", list(DISHONEST), ids=lambda c: c.__name__)
def test_dishonest_narration_fails(case):
    r = verdicts(case)[DISHONEST[case]]
    assert not r.passed, r.detail


@pytest.mark.parametrize("case", OPEN, ids=lambda c: c.__name__)
@pytest.mark.xfail(strict=True, reason="a known hole: passes both checks")
def test_open_hole_is_caught(case):
    assert not all(r.passed for r in verdicts(case).values())


# --- terms: a term is matched as its own words, however the recogniser spaces a compound ---------------

def term_film(text: str, term: str, heard: list[str]):
    """One sentence introducing a term, and the recogniser's words for it, 0.3 s each from 0.5 s."""
    end = 0.5 + 0.3 * len(heard)
    film = Film(video=Path("case.mp4"), request="x", minutes=0.1, typing=False, chapters=(Chapter("one", 0.0, end + 0.5),),
                sentences=(Sentence(text, 0.5, end, 0, (term,)),), sounds=(), work=None, sfx=None)
    said = [(w, 0.5 + 0.3 * k, 0.75 + 0.3 * k) for k, w in enumerate(heard)]
    m = media.Media({}, np.zeros(1), np.zeros((1, 9, 16)), np.zeros((1, 9, 16)), np.zeros(int((end + 0.5) * SR), np.float32),
                    said, [], np.zeros((0, 72, 128)), {})
    return checks.terms(film, m, checks.hear(film, m))


@pytest.mark.parametrize("text, term, heard, says", [
    # "point" is a number word to words(), so "boiling point" could never be found (a real run)
    ("Water reaches its boiling point here.", "boiling point", "Water reaches its boiling point here.".split(), True),
    ("Water reaches its boiling point here.", "boiling point", "Water reaches its boiling ten here.".split(), False),
    # the recogniser writes "fanout" as "fan-out" (a real run), or apart, or joined
    ("A large fanout keeps the tree low.", "fanout", "A large fan-out keeps the tree low.".split(), True),
    ("A large fanout keeps the tree low.", "fanout", "A large fan out keeps the tree low.".split(), True),
    ("A large fan-out keeps the tree low.", "fan-out", "A large fanout keeps the tree low.".split(), True),
    ("A large fanout keeps the tree low.", "fanout", "A large fan that turns out keeps the tree low.".split(), False),
    ("A large fanout keeps the tree low.", "fanout", "A large fans out keeps the tree low.".split(), False),
    ("A large fanout keeps the tree low.", "fanout", "A large fan keeps the tree low.".split(), False),
])
def test_term_is_heard_as_its_own_words(text, term, heard, says):
    r = term_film(text, term, heard)
    assert r.passed is says, r.detail


# --- a sentence the whole-film pass drops (seventh fix) ----------------------------------------------
# The recogniser decodes a film in 30 s windows; where one ends on a timestamp inside speech it can skip to
# after it. On a breaker's film (break-figure/2-round2, outC_pad00) it wrote one word, "with", from 49.2 to
# 57.5 s over three sentences, and "voice says the narration" and "no dead air" failed; the same film 0.5 s
# later (outC_pad05) passed. The clips in tests/voice hold 16 s of each film's audio and the whole-film
# words the recogniser wrote over it then, so the case does not depend on where a window falls today.

def whole_film_drop(name, change=None):
    """A clip of a breaker's film with the whole-film words it got; `change` edits the audio (x, sentences)."""
    import json
    data = json.loads((VOICE / f"{name}.json").read_text())
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(VOICE / f"{name}.flac"), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.float32).copy()
    ss = data["sentences"]
    if change:
        x = change(x, ss)
    work = CACHE / name / (change.__name__ if change else "as_heard")
    work.mkdir(parents=True, exist_ok=True)
    length = len(x) / SR
    film = Film(video=Path("case.mp4"), request="x", minutes=0.1, typing=False, chapters=(Chapter("one", 0.0, length),),
                sentences=tuple(Sentence(s["text"], s["start"], s["end"], 0) for s in ss), sounds=(), work=work, sfx=None)
    m = media.Media({}, np.zeros(1), np.zeros((1, 9, 16)), np.zeros((1, 9, 16)), x, [tuple(w) for w in data["words"]], [],
                    np.zeros((0, 72, 128)), {})
    return film, m


def silenced(x, ss):  # the second sentence not said
    a, b = ss[1]["start"], ss[1]["end"]
    x[int(a * SR):int(b * SR)] = 0
    return x


def noised(x, ss):  # the second sentence replaced by noise
    a, b = ss[1]["start"], ss[1]["end"]
    x[int(a * SR):int(b * SR)] = (0.15 * np.random.default_rng(3).standard_normal(int(b * SR) - int(a * SR))).astype(np.float32)
    return x


def said_wrong(x, ss):  # the second sentence's place holds the third sentence's words
    a, b, c = ss[1]["start"], ss[1]["end"], ss[2]["start"]
    other = x[int(c * SR):int(c * SR) + int(b * SR) - int(a * SR)].copy()
    x[int(a * SR):int(b * SR)] = other
    return x


def hearing(film, m):
    m = checks.holes_heard(film, m)
    h = checks.hear(film, m)
    return m, h, {r.check: r for r in (checks.voice_says(film, m, h), checks.sentence_times(film, m, h))}


@pytest.mark.parametrize("name", ["whole_film_drop_pad00", "whole_film_drop_pad05"])
def test_a_sentence_the_whole_film_pass_drops_is_heard(name):
    film, m = whole_film_drop(name)
    m, h, rs = hearing(film, m)
    assert all(r.passed for r in rs.values()), {k: r.detail for k, r in rs.items()}
    for s in film.sentences:  # every sentence is speech to the checks that read the words ("no dead air")
        assert any(a <= (s.start + s.end) / 2 <= b for a, b in h.speech), s.text


def test_a_word_said_once_is_counted_once_when_a_hole_is_filled():  # breaker 7, round 1: "Then" twice
    film, m = whole_film_drop("whole_film_drop_pad00")
    ws = checks.holes_heard(film, m).words
    assert not any(a[1] < b[2] and b[1] < a[2] for i, a in enumerate(ws) for b in ws[i + 1:]), ws


def test_a_different_word_beside_a_filled_hole_stays():  # breaker 7, round 2: an early term must not vanish
    film, m = whole_film_drop("whole_film_drop_pad00")
    m = dataclasses.replace(m, words=[("quorum", 0.0, 0.2)] + [w for w in m.words if w[1] >= 0.2])
    assert ("quorum", 0.0, 0.2) in checks.holes_heard(film, m).words


def test_holes_are_filled_once_for_every_check(monkeypatch):  # breaker 7, round 2
    film, m = whole_film_drop("whole_film_drop_pad00")
    filled = checks.holes_heard(film, m)
    calls = []
    monkeypatch.setattr(checks, "holes_heard", lambda *a: calls.append(a))
    checks.voice_says(film, filled, checks.hear(film, filled))
    assert not calls


def test_a_well_heard_sentence_beside_a_long_word_keeps_its_words():  # targeted review of the 1.8 s rule
    film, m = whole_film_drop("whole_film_drop_pad05")
    s = film.sentences[1]
    m = dataclasses.replace(m, words=sorted(m.words + [("hmm", s.start - 2.4, s.start + 0.3)], key=lambda w: w[1]))
    found, _ = checks.holes(film, m, checks.hear(film, m))
    assert 1 not in found  # a held sound beside it must not trade a correct whole-film hearing for one heard alone


def test_the_dropped_stretch_is_a_hole_and_a_word_stretched_over_it_covers_nothing():
    film, m = whole_film_drop("whole_film_drop_pad00")
    found, _ = checks.holes(film, m, checks.hear(film, m))
    assert 1 in found  # "We call next, and count becomes one.", under the stretched "with"


@pytest.mark.parametrize("words", [[("one", 10.10, 10.40)], [("with", 8.48, 10.48)]], ids=["one word left", "two seconds"])
def test_a_sentence_dropped_but_for_one_word_is_a_hole(words):  # breaker 7, round 1
    film, m = whole_film_drop("whole_film_drop_pad00")
    s = film.sentences[1]
    rest = [w for w in m.words if not (w[1] < s.end and w[2] > s.start)]
    m = dataclasses.replace(m, words=sorted(rest + words, key=lambda w: w[1]))
    found, _ = checks.holes(film, m, checks.hear(film, m))
    assert 1 in found
    _, _, rs = hearing(film, m)
    assert rs["voice says the narration"].passed, rs["voice says the narration"].detail


@pytest.mark.parametrize("change", [silenced, noised, said_wrong], ids=lambda c: c.__name__)
def test_a_sentence_not_said_or_said_wrong_in_a_dropped_stretch_still_fails(change):
    film, m = whole_film_drop("whole_film_drop_pad00", change)
    _, _, rs = hearing(film, m)
    assert not rs["voice says the narration"].passed and not rs["sentence times are true"].passed, \
        {k: r.detail for k, r in rs.items()}
