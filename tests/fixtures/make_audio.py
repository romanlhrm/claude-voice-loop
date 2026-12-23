"""Test audio: text -> 16 kHz mono 16-bit WAV through Kokoro, cached by hash, never re-made.

The two voices below are not the helper's own voice (bm_george). The first is
the default; pass voice=VOICES[1] to try the second when the recogniser misses
a short command from synthetic audio.
"""
import hashlib
import json
import wave
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

VOICES = ("af_heart", "am_michael")
ROOT = Path(__file__).parents[2]
CACHE = Path(__file__).parent / "audio"     # git-ignored
LEAD_S = 0.2

_kokoro = None


def _engine():
    global _kokoro
    if _kokoro is None:
        from kokoro_onnx import Kokoro
        cfg = json.loads((ROOT / "voice-loop.config.json").read_text(encoding="utf-8"))
        _kokoro = Kokoro(cfg["kokoro_model"], cfg["kokoro_voices"])
    return _kokoro


def wav_for(text: str, voice: str = VOICES[0]) -> Path:
    assert voice in VOICES
    path = CACHE / (hashlib.sha256(f"{voice}|{text}".encode("utf-8")).hexdigest()[:16] + ".wav")
    if path.exists():
        return path
    samples, sr = _engine().create(text, voice=voice, speed=1.0, lang="en-us")
    pcm = resample_poly(samples, 16000, sr)
    pcm = np.concatenate([np.zeros(int(LEAD_S * 16000)), pcm])
    pcm = (np.clip(pcm, -1, 1) * 32767).astype(np.int16)
    CACHE.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm.tobytes())
    tmp.replace(path)
    return path
