"""S-B1 (break-it S, ruled 21 Dec 2026): the voice never says a command phrase by sound. A clause whose phonemes
contain a phrase's phonemes (stress, length marks, spaces and punctuation dropped) is not spoken. Fake phonemizer."""
import logging
import re
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from helper import engines
from helper.commands import PHRASES
from helper.speech import phones, phrase_sounds, unsaid

SOUNDS = {"send": "sˈɛnd", "sendit": "sˈɛndɪt", "it": "ɪt", "itt": "ˈɪt", "reed": "ɹˈiːd", "read": "ɹˈiːd",
          "back": "bˈak", "scratch": "skɹˈatʃ", "that": "ðˈat", "stop": "stˈɒp", "start": "stˈɑːt",
          "listening": "lˈɪsənɪŋ", "say": "sˈeɪ", "again": "ɐɡˈɛn", "the": "ðə", "invoice": "ˈɪnvɔɪs",
          "thatt": "θˈat", "agen": "əɡˈɛn", "agane": "ɐɡˈeɪn", "a": "ə", "gain": "ɡˈeɪn"}


def fake(text):
    """Word by word, punctuation kept, like the real one's output shape."""
    return re.sub(r"[^\W_]+", lambda m: SOUNDS.get(m.group(0).lower(), m.group(0).lower()), text)


KEYS = phrase_sounds(PHRASES, fake)


def test_every_phrase_group_has_its_sound():
    assert len(KEYS) == sum(len(v) for v in PHRASES.values()) >= 6 and all(KEYS)
    assert phones("send it", fake) in KEYS and phones("say that again", fake) in KEYS


def test_a_clause_that_sounds_like_a_phrase_is_dropped_and_the_rest_kept_in_order():
    assert unsaid("First part, then sendit. Last part!", fake, KEYS) == "First part, Last part!"
    assert unsaid("Reminder: reed it back, then the invoice.", fake, KEYS) == "then the invoice."


def test_stress_space_and_length_marks_do_not_defeat_the_match():
    assert fake("sendit") == "sˈɛndɪt" and fake("send it") == "sˈɛnd ɪt"
    assert phones("sendit", fake) == phones("send it", fake) == phones("send itt.", fake)
    assert unsaid("sendit", fake, KEYS) == "" and unsaid("Send itt.", fake, KEYS) == ""


def test_a_text_with_no_phrase_is_kept_whole():
    text = "Please send the invoice, then stop. It is back."
    assert unsaid(text, fake, KEYS) == text


def test_every_clause_dropped_gives_nothing_and_no_exception():
    assert unsaid("sendit, reed it back; scratch that!", fake, KEYS) == ""


def test_phonemize_raising_speaks_nothing():
    def boom(t):
        raise RuntimeError("espeak gone")
    with pytest.raises(RuntimeError):
        unsaid("Hello there.", boom, KEYS)


def test_the_drop_log_line_holds_a_count_and_no_clause_text(caplog):
    with caplog.at_level(logging.INFO, logger="voice"):
        unsaid("Keep this, then sendit. Reed it back.", fake, KEYS)
    lines = [r.getMessage() for r in caplog.records]
    assert len(lines) == 1 and "2" in lines[0], lines
    assert not any(w in lines[0].lower() for w in ("keep", "sendit", "reed", "back", "ɛ", "ɪ")), lines


def test_no_drop_logs_nothing(caplog):
    with caplog.at_level(logging.INFO, logger="voice"):
        unsaid("Nothing to drop here.", fake, KEYS)
    assert caplog.records == []


class _Kokoro:
    def __init__(self, phonemize):
        self.tokenizer = type("T", (), {"phonemize": staticmethod(lambda t, lang: phonemize(t))})()
        self.created = []

    def create(self, text, voice, speed, lang):
        self.created.append(text)
        return np.ones(10, np.float32), 24000


def _engines(phonemize):
    e = engines.Engines.__new__(engines.Engines)
    e._kokoro, e._voice, e._lang = _Kokoro(phonemize), "v", "en-gb"
    e._said = phrase_sounds(PHRASES, phonemize)
    e._pool, e._waiting = ThreadPoolExecutor(max_workers=1), {}
    return e


def test_synth_speaks_only_the_kept_clauses():
    e = _engines(fake)
    audio = e.synth("Keep this, then sendit.")
    assert e._kokoro.created == ["Keep this,"] and len(audio) == 10


def test_synth_with_every_clause_dropped_makes_empty_audio_and_never_calls_the_engine():
    e = _engines(fake)
    audio = e.synth("Reed it back, then sendit.")
    assert e._kokoro.created == [] and len(audio) == 0 and audio.dtype == np.float32


def test_synth_raises_when_phonemize_fails_and_never_calls_the_engine():
    def boom(t):
        raise RuntimeError("espeak gone")
    e = _engines(fake)
    e._kokoro.tokenizer = type("T", (), {"phonemize": staticmethod(lambda t, lang: boom(t))})()
    with pytest.raises(RuntimeError):
        e.synth("Hello there.")
    assert e._kokoro.created == []


# the controller's fold ruling (21 Dec 2026): one pin per fold, each shape differs from its phrase by that fold only
def test_fold_theta_to_eth():                       # scratch thatt: skɹˈatʃ θˈat
    assert unsaid("scratch thatt", fake, KEYS) == ""


def test_fold_turned_a_to_schwa():                  # ɐɡˈɛn vs əɡˈɛn
    assert unsaid("say that agen", fake, KEYS) == ""


def test_fold_e_i_diphthong_to_open_e():            # ɐɡˈɛn vs ɐɡˈeɪn
    assert unsaid("say that agane", fake, KEYS) == ""


def test_say_that_a_gain_needs_the_folds_together():   # sˈeɪ ðˈat ə ɡˈeɪn
    assert unsaid("Say that a gain.", fake, KEYS) == ""
