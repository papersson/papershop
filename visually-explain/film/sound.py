"""The sound: the narration laid on the chapter's time, and a key heard on the frame it is seen."""
from __future__ import annotations

import numpy as np

from . import words
from .pictures.stage import Timeline


def track(timeline: Timeline, spoken: list[words.Spoken]) -> tuple[np.ndarray, np.ndarray]:
    """The chapter's audio and its effects alone, both mono float32 at words.RATE and exactly as
    long as the timeline."""
    raise NotImplementedError
