import numpy as np

from helper.tones import tone


def test_tones_are_short_and_distinct():
    names = ["sent", "cleared", "nothing", "paused", "resumed"]
    ts = [tone(n) for n in names]
    assert all(0.05 * 24000 <= len(t) <= 0.2 * 24000 and np.max(np.abs(t)) <= 1.0 for t in ts)
    assert len({t.tobytes() for t in ts}) == 5


def test_tone_rate_scales_length_and_unknown_name_raises():
    assert len(tone("sent", 48000)) == 2 * len(tone("sent", 24000))
    try:
        tone("bogus")
    except KeyError:
        pass
    else:
        raise AssertionError("unknown tone must raise")
