"""The helper's loop: one state machine that owns the mic gate, the speaking rules
and the watchdogs (invariant clause 5: nothing heard while Claude's voice plays
reaches the box). No device, no model: engines come in from outside.

Engines (Task 5B implements this, the fakes in tests/unit/fakes.py mirror it):
    rate: int                      samples per second of synth() and tone audio
    vad(frame) -> float            speech probability of one 512-sample frame
    transcribe(audio) -> str       may raise
    synth(text) -> np.ndarray      one chunk (<= 300 chars); may raise
    prefetch(texts)                the chunks still to come, handed over once the current one
                                   plays, to be synthesised meanwhile; returns at once
    play_start(audio) -> token     returns at once; the end is reported by
                                   loop.on_play_done(token) when the last sample has been
                                   handed to the device (it still sounds for out_latency s)
    play_stop()                    stops the current speech playback; once it returns no
                                   further sample is handed to the device, those already
                                   handed over still sound for out_latency seconds; the
                                   prefetched chunks not yet started are dropped
    out_latency: float             the speaker's reported output latency, seconds; the gate
                                   reopens at end + out_latency + after_speech_s
    vad_reset()                    clears a recurrent VAD state; called whenever the gate
                                   closes (frames then stop flowing to vad)
    play_tone(audio)               own output, fire and forget, no event, never
                                   touches the gate or the speech
Clock: an object with now() -> float (seconds, monotonic).

What the loop leaves to its caller (main.py) and to the add-on:
  - vad() or any engine call other than synth/prefetch/play_start/play_stop/play_tone/transcribe
    raising escapes on_frame and leaves the loop live with no `done` and no `error`.
    main.py treats any exception that escapes a Loop method as fatal (helper_crashed).
  - On exit (`done`) a pending or playing `speak` is never answered with `spoke`; the
    add-on clears its speaking id when the helper exits.
  - cfg["after_speech_s"] has no range check here; main.py's bad_config rejects a value
    below 0 (and any missing key; the Loop raises KeyError at construction).
  - If play_stop raises, the loop logs it, emits error tts_failed and keeps the gate
    closed until that chunk's estimated end plus out_latency plus after_speech_s.
  - The stall deadline of a chunk starts when play_start returns (estimated end + 5 s),
    so play_start must return at once and report the end through on_play_done(token).

Every on_* method is called from the one loop thread. Calls made while an event is
being handled (a fake engine feeding frames from inside play_start) are queued and
run after the handler returns, in order.
"""
import logging
import math
import time
from collections import deque

from .commands import Parsed, parse_utterance, words
from .endpoint import Endpointer
from .protocol import encode
from .speech import chunks
from .tones import tone

log = logging.getLogger("voice.helper.loop")

NO_MIC_S = 2.0        # no frame at all
ZERO_S = 5.0          # only all-zero frames
STALL_S = 5.0         # playback not finished by its own length plus this
MIC_WARNING = "I can't hear the microphone"


class MonotonicClock:
    def now(self) -> float:
        return time.monotonic()


class _Speech:
    def __init__(self, kind, id, parts):
        self.kind = kind          # "speak" answers with `spoke`; the rest are the helper's own
        self.id = id
        self.parts = parts
        self.i = 0
        self.token = None
        self.deadline = math.inf
        self.est_end = 0.0        # when the chunk playing now ends by itself


class Loop:
    def __init__(self, engines, emit, cfg, clock):
        self.eng = engines
        self._emit = emit
        self.cfg = cfg
        self.clock = clock
        self._ep = Endpointer(start=cfg["vad_start"], end=cfg["vad_end"],
                              silence_s=cfg["silence_s"], max_s=cfg["max_utterance_s"],
                              preroll_s=cfg["preroll_s"])
        self._after = cfg["after_speech_s"]
        self._q = deque()
        self._draining = False
        self._started = False
        self.done = False             # a fatal error (no mic): the caller exits; quit and moved are main.py's
        self.exit_reason = None
        self._paused = False
        self._sp = None               # the speech playing, if any
        self._pending = None          # a speak that arrived while hearing: (id, text)
        self._last_reply = None
        self._gate_open_at = 0.0
        self._hold = 0.0              # a play_stop failed: audio may play until then
        self._seq = 0
        self._vis = None              # the last state line emitted
        self._last_frame = 0.0
        self._zero_since = None
        self._mic_silent = False
        self._warned = False

    # ---- state -------------------------------------------------------------

    @property
    def state(self) -> str:
        if self.done:
            return "exited"
        if not self._started:
            return "loading"
        if self._sp is not None:
            return "speaking"
        if self._ep.hearing:
            return "hearing"
        return "paused" if self._paused else "listening"

    def _visible(self):
        """What the status line may say. Speaking lasts until the gate reopens (C14)."""
        if self._gate_closed() and self.state in ("listening", "paused"):
            return "speaking"
        return self.state

    def _gate_closed(self) -> bool:
        return self.clock.now() < self._gate_open_at

    # ---- events in ---------------------------------------------------------

    def start(self, load_s=0.0, rss_mb=0):
        self._push(("start", load_s, rss_mb))

    def on_frame(self, frame):
        self._push(("frame", frame))

    def on_op(self, op):
        self._push(("op", op))

    def on_play_done(self, token):
        self._push(("done", token))

    def tick(self):
        self._push(("tick",))

    def _push(self, ev):
        self._q.append(ev)
        if self._draining:
            return
        self._draining = True
        try:
            while self._q:
                ev = self._q.popleft()
                if self.done:
                    continue
                getattr(self, "_h_" + ev[0])(*ev[1:])
                if not self.done:
                    self._sync_state()
        finally:
            self._draining = False

    # ---- handlers ----------------------------------------------------------

    def _h_start(self, load_s, rss_mb):
        now = self.clock.now()
        self._started = True
        self._last_frame = now
        self._out("ready", protocol=1, load_s=load_s, rss_mb=rss_mb)
        self._begin("voice_on", "Voice on")

    def _h_frame(self, frame):
        if not self._started:
            return  # nothing is heard before `ready`
        now = self.clock.now()
        self._last_frame = now
        if frame.any():
            self._zero_since = None
            if self._mic_silent:
                self._mic_silent = False
                self._out("mic", ok=True)
        elif self._zero_since is None:
            self._zero_since = now
        self._watchdogs()
        if self.done or self._gate_closed():
            return  # gated frames are discarded, never buffered
        audio = self._ep.feed(self.eng.vad(frame), frame)
        if audio is not None:
            self._utterance(audio)

    def _h_tick(self):
        self._watchdogs()

    def _h_done(self, token):
        sp = self._sp
        if sp is None or token != sp.token:
            return  # the end of a playback that is no longer current (C13)
        sp.i += 1
        self._play_next()

    def _h_op(self, op):
        if not self._started:
            log.warning("op before ready dropped")
            return  # like frames: nothing is spoken or answered before `ready`
        name = op.get("op")
        if name == "speak":
            self._op_speak(op)
        elif name == "stop":
            self._stop()
        elif name == "tone":
            self._tone(op.get("name"))

    # ---- speaking: one routine, one gate -----------------------------------

    def _op_speak(self, op):
        sid, text = op.get("id"), op.get("text")
        if not isinstance(sid, str) or not isinstance(text, str):
            log.warning("bad speak op ignored")
            if isinstance(sid, str):
                self._out("spoke", id=sid, ok=False, stopped=False)
            return
        if op.get("reply") is True:
            self._last_reply = text
        if self._ep.hearing:  # wait for that utterance to end
            if self._pending is not None:
                self._out("spoke", id=self._pending[0], ok=True, stopped=True)
            self._pending = (sid, text)
            return
        self._begin("speak", text, sid)

    def _begin(self, kind, text, sid=None):
        if self._sp is not None:
            self._abort(stopped=True)  # replaced: the old one is answered first
        parts = chunks(text)
        if not parts:
            if kind == "speak":
                self._out("spoke", id=sid, ok=True, stopped=False)
            return
        self._sp = _Speech(kind, sid, parts)
        self._ep.reset()
        self._safe(self.eng.vad_reset)
        self._gate_open_at = math.inf
        self._sync_state()            # H1: « speaking » goes out before the synth, the gate is already closed
        self._play_next()

    def _play_next(self):
        sp = self._sp
        if sp.i >= len(sp.parts):
            self._end(ok=True)
            return
        try:
            audio = self.eng.synth(sp.parts[sp.i])
            self._busy_done()
            sp.token = self.eng.play_start(audio)
            sp.est_end = self.clock.now() + len(audio) / self.eng.rate
            sp.deadline = sp.est_end + STALL_S
            self._safe(self.eng.prefetch, sp.parts[sp.i + 1:])
        except Exception:
            self._busy_done()
            log.exception("synth or playback failed")
            self._fail()

    def _end(self, ok, stopped=False):
        sp, self._sp = self._sp, None
        self._gate_open_at = max(self.clock.now(), self._hold) + self.eng.out_latency + self._after
        if sp.kind == "speak":
            self._out("spoke", id=sp.id, ok=ok, stopped=stopped)

    def _stop_playback(self, sp):
        """A play_stop that raises leaves the gate closed until the chunk ends by itself."""
        try:
            self.eng.play_stop()
        except Exception:
            log.exception("play_stop failed")
            self._hold = max(self._hold, sp.est_end)
            self._out("error", code="tts_failed", detail="could not stop the speech")

    def _abort(self, stopped):
        self._stop_playback(self._sp)
        self._end(ok=True, stopped=stopped)

    def _fail(self):
        self._stop_playback(self._sp)
        self._end(ok=False)
        self._out("error", code="tts_failed", detail="speech did not play")

    def _stop(self):
        if self._pending is not None:
            sid, _ = self._pending
            self._pending = None
            self._out("spoke", id=sid, ok=True, stopped=True)
        if self._sp is not None:
            self._abort(stopped=True)

    def _tone(self, name):
        try:
            audio = tone(name, self.eng.rate)
        except (KeyError, TypeError):
            log.warning("unknown tone ignored")
            return
        self._safe(self.eng.play_tone, audio)

    # ---- utterances --------------------------------------------------------

    def _utterance(self, audio):
        try:
            self._handle(audio)
        finally:
            if self._pending is not None and not self.done and not self._ep.hearing:
                sid, text = self._pending
                self._pending = None
                self._begin("speak", text, sid)

    def _handle(self, audio):
        try:
            transcript = self.eng.transcribe(audio).strip()
            self._busy_done()
        except Exception:
            self._busy_done()
            log.exception("transcription failed")
            self._out("error", code="stt_failed", detail="transcription failed")
            return
        if self.cfg.get("debug_transcripts"):
            log.debug("heard: %s", transcript)
        if not transcript:
            log.info("empty transcript dropped")
            return
        if self._ep.capped:   # H3: the 30 s cap is not an utterance end: plain text, never a command
            p = Parsed("" if self._paused else transcript, None)
        else:
            p = parse_utterance(transcript, self._paused)
        if p.cmd == "pause":
            self._paused = True
            self._tone("paused")
        elif p.cmd == "resume":
            self._paused = False
            self._tone("resumed")
        elif p.cmd == "repeat":
            if self._last_reply is not None:
                self._begin("repeat", self._last_reply)
        else:
            if words(p.text):
                self._seq += 1
                self._out("text", seq=self._seq, text=p.text)
            elif p.cmd is None:
                log.info("transcript without words dropped")
            if p.cmd:
                self._seq += 1
                self._out("cmd", seq=self._seq, name=p.cmd)

    # ---- watchdogs and exits -----------------------------------------------

    def _busy_done(self):
        """Time the loop thread spent inside an engine call is not a missing mic."""
        self._last_frame = max(self._last_frame, self.clock.now())

    def _watchdogs(self):
        if not self._started:
            return
        now = self.clock.now()
        if now - self._last_frame >= NO_MIC_S:
            self._out("error", code="no_mic", detail="no audio frame for 2 s")
            self._exit("no_mic")
            return
        if self._zero_since is not None and not self._mic_silent \
                and now - self._zero_since >= ZERO_S:
            self._mic_silent = True
            self._warned = False
            self._out("error", code="mic_silent", detail="only silence from the mic for 5 s")
        if self._sp is not None and now >= self._sp.deadline:
            log.warning("speaker stalled")
            self._fail()
        if self._mic_silent and not self._warned and self._sp is None and not self._ep.hearing:
            self._warned = True
            self._begin("warn", MIC_WARNING)

    def _exit(self, reason):
        if self._sp is not None:
            self._safe(self.eng.play_stop)
        self.exit_reason = reason
        self.done = True

    # ---- plumbing ----------------------------------------------------------

    def _sync_state(self):
        vis = self._visible()
        if vis != self._vis and vis != "loading":
            self._vis = vis
            self._out("state", state=vis)

    def _out(self, ev, **fields):
        self._emit(encode(ev, **fields))

    @staticmethod
    def _safe(fn, *args):
        try:
            fn(*args)
        except Exception:
            log.exception("engine call failed")
