import numpy as np

from helper.endpoint import Endpointer


def run(ep, probs): return [u for p in probs if (u := ep.feed(p, np.full(512, p, np.float32))) is not None]


def test_pause_under_limit_does_not_split():   # 15 frames = 0.48 s of silence inside speech
    assert len(run(Endpointer(), [0.9]*30 + [0.1]*15 + [0.9]*30 + [0.1]*25)) == 1


def test_silence_of_0_7_s_ends_the_utterance():  # 22 frames = 0.704 s
    assert len(run(Endpointer(), [0.9]*30 + [0.1]*22)) == 1


def test_between_thresholds_keeps_hearing():    # 0.4 is above end, below start
    ep = Endpointer(); run(ep, [0.9]*10 + [0.4]*40); assert ep.hearing


def test_cap_at_30_s():
    assert len(run(Endpointer(), [0.9]*940)) == 1


def test_preroll_is_the_9_frames_before_speech():
    out = run(Endpointer(), [0.2]*20 + [0.9]*30 + [0.1]*22)[0]
    assert np.all(out[:9*512] == np.float32(0.2)) and out[9*512] == np.float32(0.9)


def test_reset_drops_a_half_heard_utterance():
    ep = Endpointer(); run(ep, [0.9]*10); ep.reset(); assert not ep.hearing and run(ep, [0.1]*30) == []


def test_reset_clears_preroll():
    ep = Endpointer(); run(ep, [0.2]*9); ep.reset()
    out = run(ep, [0.9]*30 + [0.1]*22)[0]
    assert out[0] == np.float32(0.9)


def test_caller_buffer_reuse_does_not_change_utterance():
    ep = Endpointer(); buf = np.zeros(512, np.float32); out = None
    for p in [0.2]*3 + [0.9]*10 + [0.1]*22:
        buf[:] = p
        out = ep.feed(p, buf) if out is None else out
    assert out is not None and out[0] == np.float32(0.2) and out[3*512] == np.float32(0.9)
