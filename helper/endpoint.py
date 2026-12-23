"""Pause detection: turns per-frame speech probabilities into finished utterances.

Pure module: numpy only, no model, no device.
"""
import math
from collections import deque

import numpy as np


class Endpointer:
    def __init__(self, start=0.5, end=0.35, silence_s=0.7, max_s=30.0,
                 preroll_s=0.3, frame_s=0.032):
        self.start = start
        self.end = end
        self._silence_frames = math.ceil(silence_s / frame_s - 1e-9)
        self._max_frames = math.ceil(max_s / frame_s - 1e-9)
        self._preroll = deque(maxlen=int(preroll_s / frame_s))
        self.reset()

    def reset(self):
        self.hearing = False
        self.capped = False           # the last utterance returned was ended by max_s, not by silence
        self._preroll.clear()
        self._frames = []
        self._quiet = 0

    def feed(self, prob, frame):
        if not self.hearing:
            if prob >= self.start:
                self.hearing = True
                self._frames = list(self._preroll) + [frame.copy()]
                self._preroll.clear()
                self._quiet = 0
            else:
                self._preroll.append(frame.copy())
            return None
        self._frames.append(frame.copy())
        # between end and start counts as speech: only a clear drop is silence
        self._quiet = self._quiet + 1 if prob < self.end else 0
        if self._quiet >= self._silence_frames or len(self._frames) >= self._max_frames:
            out = np.concatenate(self._frames)
            capped = self._quiet < self._silence_frames
            self.reset()
            self.capped = capped
            return out
        return None
