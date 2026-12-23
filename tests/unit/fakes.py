"""Fakes for the loop tests: a clock, fake engines, a line collector, and drivers.

The fake player is synchronous by default: play_start feeds the frames of the whole
playback (quiet, non-zero) to the loop, runs a function queued with mid_play halfway,
then reports the end with on_play_done(token). The loop queues what is fed to it from
inside a handler, so this is safe.
"""
import json

import numpy as np

from helper.loop import Loop

RATE = 24000
FRAME = 512
FRAME_S = 0.032
QUIET = np.full(FRAME, 0.01, dtype=np.float32)   # silence with a noise floor: non-zero
SPEECH = np.full(FRAME, 0.5, dtype=np.float32)   # the fake vad calls this speech
ZEROS = np.zeros(FRAME, dtype=np.float32)

CFG = {"vad_start": 0.5, "vad_end": 0.35, "silence_s": 0.7, "max_utterance_s": 30,
       "preroll_s": 0.3, "after_speech_s": 0.4, "debug_transcripts": False}


class FakeClock:
    def __init__(self, t=100.0):
        self.t = t

    def now(self):
        return self.t

    def advance(self, s):
        self.t += s


class Out:
    def __init__(self, clock):
        self.clock = clock
        self.items = []          # (clock time, line dict)

    def emit(self, line):
        assert "\n" not in line
        self.items.append((self.clock.now(), json.loads(line)))

    def lines(self):
        return [d for _, d in self.items]

    def of(self, ev):
        return [d for d in self.lines() if d["ev"] == ev]

    def last(self, ev):
        return self.of(ev)[-1]

    def times(self, ev, **match):
        return [t for t, d in self.items
                if d["ev"] == ev and all(d.get(k) == v for k, v in match.items())]


class FakeEngines:
    rate = RATE
    out_latency = 0.0         # the speaker's reported output latency, seconds

    def __init__(self, clock):
        self.clock = clock
        self.loop = None
        self.transcript = ""
        self.played_texts = []
        self.played_tones = []
        self.prefetched = []      # (texts, playbacks ended by then, the text playing)
        self.play_end = None
        self.stopped_early = False
        self.stall_playback = False
        self.stop_raises = False
        self.synth_delay = 0.0
        self.transcribe_delay = 0.0
        self.vad_resets = 0
        self.tokens = []
        self.done_tokens = []
        self.cur = None           # (token, seconds) of the playback in progress
        self._settling = False
        self._mid = []
        self._audio_text = []     # (array, text): the array is kept alive so identity is stable

    def estimated(self, text):
        return 0.06 * len(text)

    def vad(self, frame):
        return 0.9 if frame[0] > 0.2 else 0.0

    def vad_reset(self):
        self.vad_resets += 1

    def transcribe(self, audio):
        self.clock.advance(self.transcribe_delay)
        return self.transcript

    def synth(self, text):
        self.clock.advance(self.synth_delay)
        audio = np.full(int(self.estimated(text) * RATE), 0.1, dtype=np.float32)
        self._audio_text.append((audio, text))
        return audio

    def prefetch(self, texts):
        self.prefetched.append((list(texts), list(self.done_tokens), self.played_texts[-1]))

    def play_start(self, audio):
        """Returns at once. The playback runs in settle(), in real time, after the
        loop call that started it returns (see make())."""
        token = len(self.tokens) + 1
        self.tokens.append(token)
        self.played_texts.append(next(t for a, t in self._audio_text if a is audio))
        if not self.stall_playback:
            self.cur = (token, len(audio) / RATE)
        return token

    def settle(self):
        """Play what play_start started: frames in 32 ms steps, the mid_play function
        halfway, then on_play_done(token). A play_stop or a replacement ends this
        token's feeding, and its done is never sent (C13)."""
        if self._settling:
            return
        self._settling = True
        try:
            while self.cur is not None:
                token, total = self.cur
                t0 = self.clock.now()
                mid_done = False
                while self.cur is not None and self.cur[0] == token \
                        and self.clock.now() - t0 < total - 1e-9:
                    if not mid_done and self.clock.now() - t0 >= total / 2:
                        mid_done = True
                        if self._mid:
                            self._mid.pop(0)()
                            continue
                    idle(self.loop, self, FRAME_S)
                if self.cur is not None and self.cur[0] == token:
                    self.cur = None
                    self.play_end = self.clock.now()
                    self.done_tokens.append(token)
                    self.loop.on_play_done(token)
        finally:
            self._settling = False

    def play_stop(self):
        self.stopped_early = True
        if self.stop_raises:
            raise RuntimeError("PortAudio error")   # the audio keeps playing
        self.cur = None

    def play_tone(self, audio):
        self.played_tones.append(audio)


def mid_play(eng, fn):
    eng._mid.append(fn)


def _feed(loop, eng, frame, seconds):
    n = round(seconds / FRAME_S)
    since = 0.0
    for _ in range(n):
        loop.clock.advance(FRAME_S)
        loop.on_frame(frame)
        since += FRAME_S
        if since >= 0.5:
            since = 0.0
            loop.tick()


def idle(loop, eng, seconds):
    _feed(loop, eng, QUIET, seconds)


def feed_speech(loop, eng, transcript, seconds=1.0):
    eng.transcript = transcript
    _feed(loop, eng, SPEECH, seconds)


def hear(loop, eng, transcript):
    feed_speech(loop, eng, transcript)
    idle(loop, eng, 0.8)


def begin_speech(loop, eng):
    _feed(loop, eng, SPEECH, 0.5)


def end_speech(loop, eng, transcript):
    eng.transcript = transcript
    idle(loop, eng, 0.8)


def feed_zeros(loop, eng, seconds):
    _feed(loop, eng, ZEROS, seconds)


def make(cfg=None):
    clock = FakeClock()
    eng = FakeEngines(clock)
    out = Out(clock)
    loop = Loop(eng, out.emit, {**CFG, **(cfg or {})}, clock)
    eng.loop = loop
    for name in ("start", "on_frame", "on_op", "on_play_done", "tick"):
        def wrapped(*a, _f=getattr(loop, name), **k):
            _f(*a, **k)
            eng.settle()
        setattr(loop, name, wrapped)
    return loop, eng, out


def ready():
    loop, eng, out = make()
    loop.start()
    idle(loop, eng, 1.0)
    return loop, eng, out


def speak(id, text, reply=True):
    return {"op": "speak", "id": id, "text": text, "reply": reply}
