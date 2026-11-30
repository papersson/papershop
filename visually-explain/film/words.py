"""The words, spoken: a voice kept warm between films, one sentence in, audio and word times out."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

RATE = 24_000  # samples a second, the voice's own


@dataclass(frozen=True)
class Spoken:
    samples: np.ndarray  # mono float32 at RATE, starting at the first sound and ending at the last
    starts: tuple[float, ...]  # one per word of the sentence, seconds from the first sample
    ends: tuple[float, ...]

    @property
    def seconds(self) -> float:
        return len(self.samples) / RATE


def speak(text: str, words: tuple[str, ...]) -> Spoken:
    """Speak one sentence and say when each of `words` (story.Sentence.words) starts and ends.
    The same text gives the same Spoken; it is kept in the cache under a key made from the text."""
    raise NotImplementedError
