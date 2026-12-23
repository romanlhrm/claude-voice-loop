"""Command tones: generated audio only. Playback is not here (Task 5)."""
import numpy as np

# name -> frequencies (Hz) played in sequence, each 55 ms; two notes = 110 ms
_TONES = {
    "sent": (880.0, 1320.0),
    "cleared": (660.0, 440.0),
    "nothing": (330.0, 330.0),
    "paused": (587.0, 392.0),
    "resumed": (392.0, 587.0),
}
_NOTE_S = 0.055


def tone(name: str, rate: int = 24000) -> np.ndarray:
    freqs = _TONES[name]  # KeyError on an unknown name
    n = int(_NOTE_S * rate)
    t = np.arange(n) / rate
    env = np.sin(np.pi * np.arange(n) / n) ** 2  # fade in/out, no clicks
    parts = [0.4 * np.sin(2 * np.pi * f * t) * env for f in freqs]
    return np.concatenate(parts).astype(np.float32)
