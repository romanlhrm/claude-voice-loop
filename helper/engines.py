"""The real engines: Silero VAD, Parakeet (speech to text), Kokoro (text to speech), the
speaker (sounddevice) and the audio source (PyAudio mic, or WAV files for tests).

`load` is called before the input-reader thread starts (the Windows load-order trap):
every library, model and device is loaded and used once in there. The interface the
Loop sees is the docstring of helper/loop.py. Network is never used: main.py sets
HF_HUB_OFFLINE before this module is imported.
"""
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from .commands import PHRASES
from .speech import fit, phrase_sounds, unsaid

log =logging.getLogger("voice.helper.engines")

MIC_RATE = 16000
FRAME = 512                  # Silero v5 wants exactly 512 samples at 16 kHz
FRAME_S = FRAME / MIC_RATE   # 32 ms
TAIL_S = 1.5                 # silence fed after each test file


class EngineError(Exception):
    """A load failure that ends the helper: `code` is the protocol error code."""

    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code
        self.detail = detail


# ---- audio sources: read() returns one 512-sample int16 frame ---------------------------

def _quiet_frame(rng):
    """Silence with a noise floor. All-zero frames would trip the mic_silent watchdog."""
    f = rng.integers(-2, 3, FRAME).astype(np.int16)
    f[0] = 1
    return f


class MicSource:
    def __init__(self):
        import pyaudio
        try:
            self._pa = pyaudio.PyAudio()
            self._stream = self._pa.open(format=pyaudio.paInt16, channels=1, rate=MIC_RATE,
                                         input=True, frames_per_buffer=FRAME)
            self._stream.read(FRAME, exception_on_overflow=False)
        except Exception as e:
            raise EngineError("no_mic", f"cannot open the microphone: {e}") from e

    def start(self):
        pass

    def read(self):
        return np.frombuffer(self._stream.read(FRAME, exception_on_overflow=False), dtype=np.int16)


class FileSource:
    """WAV files (16 kHz mono 16-bit) in a folder replace the mic, in real time: one frame
    per 32 ms, a noise floor when no file waits. Each file is fed in name order, then
    1.5 s of silence, then renamed `.done`."""

    def __init__(self, folder):
        self._dir = Path(folder)
        self._rng = np.random.default_rng(1)
        self._buf = np.zeros(0, dtype=np.int16)
        self._file = None
        self._next = None

    def start(self):
        self._next = time.monotonic()

    def _load(self):
        import wave
        for p in sorted(self._dir.glob("*.wav")):
            try:
                with wave.open(str(p)) as w:
                    assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, MIC_RATE)
                    pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
            except Exception:
                log.exception("unreadable test audio %s skipped", p.name)
                p.replace(p.with_name(p.name + ".done"))
                continue
            tail = np.concatenate([_quiet_frame(self._rng) for _ in range(int(TAIL_S / FRAME_S))])
            self._buf, self._file = np.concatenate([pcm, tail]), p
            return

    def read(self):
        now = time.monotonic()
        if self._next is None or now - self._next > 0.5:
            self._next = now
        time.sleep(max(0.0, self._next - now))
        self._next += FRAME_S
        if len(self._buf) == 0:
            self._load()
        if len(self._buf) == 0:
            return _quiet_frame(self._rng)
        frame, self._buf = self._buf[:FRAME], self._buf[FRAME:]
        if len(frame) < FRAME:
            frame = np.concatenate([frame, _quiet_frame(self._rng)[: FRAME - len(frame)]])
        if len(self._buf) == 0 and self._file is not None:
            self._file.replace(self._file.with_name(self._file.name + ".done"))
            self._file = None
        return frame


class FaultSource:
    """Test fault: `after_s` seconds after start(), the source blocks inside read (stall),
    delivers zeros, or raises."""

    def __init__(self, inner, kind, after_s):
        assert kind in ("stall", "zeros", "raise")
        self._inner, self._kind, self._after = inner, kind, after_s
        self._t0 = None

    def start(self):
        self._inner.start()
        self._t0 = time.monotonic()

    def read(self):
        if self._t0 is not None and time.monotonic() - self._t0 >= self._after:
            if self._kind == "stall":
                threading.Event().wait()     # a hung device: never returns
            if self._kind == "raise":
                raise RuntimeError("injected audio fault")
            time.sleep(FRAME_S)
            return np.zeros(FRAME, dtype=np.int16)
        return self._inner.read()


# ---- the speaker -------------------------------------------------------------------------

class _Player:
    """One output stream, always open. The callback plays the speech buffer and mixes the
    tones. play_stop takes the lock the callback holds while copying, so once it returns
    no further sample of that speech is written."""

    def __init__(self, rate, notify):
        import sounddevice as sd
        self._lock = threading.Lock()
        self._cur = None             # [token, audio, pos]
        self._tones = []             # [audio, pos]
        self._n = 0
        self._notify = notify
        try:
            self._stream = sd.OutputStream(samplerate=rate, channels=1, dtype="float32",
                                           callback=self._cb)
            self._stream.start()
            self.latency = float(self._stream.latency)
        except Exception as e:
            raise EngineError("no_speaker", f"cannot open the speaker: {e}") from e

    def _cb(self, out, frames, t, status):
        out[:] = 0
        done = None
        with self._lock:
            if self._cur is not None:
                tok, a, pos = self._cur
                n = min(frames, len(a) - pos)
                out[:n, 0] = a[pos:pos + n]
                self._cur[2] = pos + n
                if pos + n >= len(a):
                    self._cur, done = None, tok
            for tn in self._tones[:]:
                n = min(frames, len(tn[0]) - tn[1])
                out[:n, 0] += tn[0][tn[1]:tn[1] + n]
                tn[1] += n
                if tn[1] >= len(tn[0]):
                    self._tones.remove(tn)
        if done is not None:
            self._notify(done)

    def play_start(self, audio):
        a = np.ascontiguousarray(audio, dtype=np.float32)
        with self._lock:
            self._n += 1
            self._cur = [self._n, a, 0]
            return self._n

    def play_stop(self):
        with self._lock:
            self._cur = None

    def play_tone(self, audio):
        with self._lock:
            self._tones.append([np.ascontiguousarray(audio, dtype=np.float32), 0])


def _load_error(what, e):
    """Only a missing file (or an empty Hugging Face cache) is model_missing; any other failure is load_failed."""
    if isinstance(e, FileNotFoundError) or any(c.__name__ in ("LocalEntryNotFoundError", "NoSuchFile")
                                               for c in type(e).__mro__):
        return EngineError("model_missing", f"{what} not available: {e}")
    return EngineError("load_failed", f"{what} failed to load: {type(e).__name__}: {e}")


# ---- the bundle --------------------------------------------------------------------------

class Engines:
    def __init__(self, cfg, audio_dir=None, fault=None):
        self.on_play_done = None     # set by main before the loop starts
        self._pool = ThreadPoolExecutor(max_workers=1)   # T12-1: all synthesis; espeak is not safe on two threads
        self._waiting = {}                               # text -> future; the loop thread only
        self._load(cfg, audio_dir, fault)

    def _notify(self, token):
        if self.on_play_done is not None:
            self.on_play_done(token)

    def _load(self, cfg, audio_dir, fault):
        for key in ("kokoro_model", "kokoro_voices"):
            if not os.path.isfile(cfg[key]):
                raise EngineError("model_missing", f"{key} not found: {cfg[key]}")
        try:
            import onnx_asr
            self._stt = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3", quantization="int8")
            self._stt.recognize(np.zeros(MIC_RATE, np.float32), sample_rate=MIC_RATE)
        except Exception as e:
            raise _load_error("speech recogniser (Parakeet)", e) from e
        try:
            import torch
            from silero_vad import load_silero_vad
            self._torch = torch
            self._vad = load_silero_vad(onnx=True)
            self.vad(np.zeros(FRAME, np.int16))
            self.vad_reset()
        except Exception as e:
            raise _load_error("voice detector (Silero)", e) from e
        try:
            from kokoro_onnx import Kokoro
            self._kokoro = Kokoro(cfg["kokoro_model"], cfg["kokoro_voices"])
            if cfg["voice"] not in self._kokoro.get_voices():
                raise EngineError("bad_config", f"voice: {cfg['voice']!r} is not in {cfg['kokoro_voices']}")
            self._voice, self._lang = cfg["voice"], cfg["lang"]
            self.rate = self.synth_probe()
            self._said = phrase_sounds(PHRASES, self._phonemize)   # S-B1
        except EngineError:
            raise
        except Exception as e:
            raise _load_error("speech synthesiser (Kokoro)", e) from e
        self._player = _Player(self.rate, self._notify)
        self.out_latency = self._player.latency     # the loop's gate waits this long after the last sample
        self._player.play_tone(np.zeros(int(0.1 * self.rate), np.float32))   # one real playback
        src = FileSource(audio_dir) if audio_dir else MicSource()
        self.source = FaultSource(src, *fault) if fault else src

    def synth_probe(self):
        samples, sr = self._kokoro.create("Ready.", voice=self._voice, speed=1.0, lang=self._lang)
        return sr

    # ---- the Loop's interface ----

    def vad(self, frame):
        f32 = np.asarray(frame, dtype=np.int16).astype(np.float32) / 32768.0
        return float(self._vad(self._torch.from_numpy(f32), MIC_RATE))

    def vad_reset(self):
        self._vad.reset_states()

    def transcribe(self, audio):
        a = np.asarray(audio)
        if a.dtype.kind in "iu":
            a = a.astype(np.float32) / 32768.0
        return (self._stt.recognize(a.astype(np.float32), sample_rate=MIC_RATE) or "")

    def _phonemize(self, t):
        return self._kokoro.tokenizer.phonemize(t, self._lang)

    def prefetch(self, texts):
        for t in texts:
            if t not in self._waiting:
                self._waiting[t] = self._pool.submit(self._synth, t)

    def synth(self, text):
        f = self._waiting.pop(text, None)
        if f is None:
            self._cancel()
            f = self._pool.submit(self._synth, text)
        return f.result()

    def _cancel(self):
        for f in self._waiting.values():
            f.cancel()
        self._waiting.clear()

    def _synth(self, text):
        text = unsaid(text, self._phonemize, self._said)   # S-B1: before any audio is made
        if not text:
            return np.zeros(0, np.float32)   # every clause dropped: the player ends it at once, `spoke` ok
        pieces = fit(text, self._phonemize)   # P3
        return np.concatenate([np.asarray(self._kokoro.create(p, voice=self._voice, speed=1.0, lang=self._lang)[0],
                                          dtype=np.float32) for p in pieces])

    def play_start(self, audio):
        return self._player.play_start(audio)

    def play_stop(self):
        try:
            self._player.play_stop()     # first: the sound ends before anything else
        finally:
            self._cancel()

    def play_tone(self, audio):
        self._player.play_tone(audio)


def load(cfg, audio_dir=None, fault=None) -> Engines:
    """Load and warm every engine with one real inference each, open the speaker and the
    audio source. Raises EngineError."""
    return Engines(cfg, audio_dir, fault)
