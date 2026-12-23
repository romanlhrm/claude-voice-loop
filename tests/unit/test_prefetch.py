"""T12-1 (live acceptance): the silence between spoken sentences. The remaining parts are synthesised on one
worker thread while the current one plays. Fake synthesiser, fake player; the waits are events with a time
limit, so a broken build fails instead of hanging."""
import threading

import numpy as np
import pytest

from fakes import ready, speak
from helper import engines
from test_sb1_guard import _engines, fake


class _Synth:
    """Stands in for Kokoro: `hold` blocks the first create until `release` is set."""

    def __init__(self, inner, hold=False):
        self.tokenizer = inner.tokenizer
        self.created, self.threads = [], []
        self.started, self.release = threading.Event(), threading.Event()
        if not hold:
            self.release.set()
        self.timed_out = False      # the release never came: the caller was blocked behind this create

    def create(self, text, voice, speed, lang):
        self.created.append(text)
        self.threads.append(threading.get_ident())
        self.started.set()
        if not self.release.wait(3):
            self.timed_out = True
        return np.ones(10, np.float32), 24000


def _eng(hold=False):
    e = _engines(fake)
    e._kokoro = _Synth(e._kokoro, hold)
    return e, e._kokoro


def _drain(e):
    e._pool.submit(lambda: None).result(5)      # one worker, first in first out: all before it have ended


def test_the_rest_is_handed_to_prefetch_before_the_first_part_ends():
    loop, eng, out = ready()
    n = len(eng.prefetched)
    loop.on_op(speak("s1", "One. Two. Three."))
    texts, done, playing = eng.prefetched[n]
    assert texts == ["Two.", "Three."] and playing == "One."
    assert done == eng.done_tokens[:1]          # only « Voice on » had ended


def test_a_prefetch_that_raises_leaves_the_speech_playing():
    loop, eng, out = ready()
    calls = []

    def prefetch(texts):
        calls.append(list(texts))
        raise RuntimeError("worker gone")
    eng.prefetch = prefetch
    loop.on_op(speak("s1", "One. Two."))
    assert calls and eng.played_texts[-2:] == ["One.", "Two."]
    assert out.of("spoke") == [{"ev": "spoke", "id": "s1", "ok": True, "stopped": False}]
    assert out.of("error") == []


def test_prefetch_returns_while_the_synthesiser_is_blocked():
    e, k = _eng(hold=True)
    try:
        e.prefetch(["One.", "Two."])
        assert k.started.wait(3) and not k.timed_out and not k.release.is_set()
    finally:
        k.release.set()


def test_synth_of_a_prefetched_text_does_not_synthesise_twice():
    e, k = _eng()
    e.prefetch(["One.", "Two."])
    e.prefetch(["Two."])                        # already waiting: not submitted again
    assert len(e.synth("One.")) == 10 and len(e.synth("Two.")) == 10
    _drain(e)
    assert k.created == ["One.", "Two."]


def test_synth_takes_the_waiting_text_so_a_repeat_is_synthesised_again():
    e, k = _eng()
    e.prefetch(["Go.", "Go."])
    e.synth("Go.")
    e.synth("Go.")
    _drain(e)
    assert k.created == ["Go.", "Go."] and not e._waiting


def test_a_synth_miss_cancels_every_waiting_text():
    e, k = _eng(hold=True)
    try:
        e.prefetch(["One.", "Two.", "Three."])
        assert k.started.wait(3)
        real = e._pool.submit

        def submit(*a):
            f = real(*a)
            k.release.set()                     # the running one ends only after the miss was submitted
            return f
        e._pool.submit = submit
        assert len(e.synth("Other.")) == 10
    finally:
        k.release.set()
    _drain(e)
    assert k.created == ["One.", "Other."] and not k.timed_out


def test_play_stop_cancels_the_unstarted_and_does_not_wait_for_the_running_one():
    e, k = _eng(hold=True)
    waiting_at_stop = []

    class Player:
        def play_stop(self):
            waiting_at_stop.append([f.cancelled() for f in e._waiting.values()])
    e._player = Player()
    try:
        e.prefetch(["One.", "Two.", "Three."])
        assert k.started.wait(3)
        e.play_stop()
        assert not k.release.is_set() and not k.timed_out
    finally:
        k.release.set()
    _drain(e)
    assert waiting_at_stop == [[False, False, False]]      # the player stopped first
    assert k.created == ["One."] and not e._waiting


def test_a_synthesis_error_surfaces_from_synth():
    e, k = _eng()

    def create(*a, **kw):
        raise ValueError("bad phonemes")
    k.create = create
    e.prefetch(["One."])                        # raises nothing here
    with pytest.raises(ValueError):
        e.synth("One.")
    with pytest.raises(ValueError):
        e.synth("Two.")                         # not prefetched


def test_synthesis_never_runs_on_two_threads_at_once(monkeypatch):
    e, k = _eng()
    monkeypatch.setattr(engines.Engines, "_load", lambda *a: None)
    e._pool = engines.Engines(None)._pool       # the worker the real constructor makes, not the helper's
    lock, second, inside, most = threading.Lock(), threading.Event(), [0], [0]
    plain = k.create

    def create(*a, **kw):
        with lock:
            inside[0] += 1
            most[0] = max(most[0], inside[0])
            if inside[0] > 1:
                second.set()
        second.wait(0.3)                        # gives another thread the time to come in
        try:
            return plain(*a, **kw)
        finally:
            with lock:
                inside[0] -= 1
    k.create = create
    e.prefetch(["One.", "Two."])
    e.synth("One.")
    e.synth("Two.")
    e.synth("Three.")                           # a miss goes to the worker too
    assert most[0] == 1
    assert len(set(k.threads)) == 1 and k.threads[0] != threading.get_ident()


def test_the_command_phrase_guard_applies_to_a_prefetched_text():
    e, k = _eng()
    e.prefetch(["Keep this, then sendit.", "Reed it back."])
    assert len(e.synth("Keep this, then sendit.")) == 10
    assert len(e.synth("Reed it back.")) == 0
    assert k.created == ["Keep this,"]
