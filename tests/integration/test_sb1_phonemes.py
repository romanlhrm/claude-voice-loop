"""S-B1 with the real Kokoro phonemizer: the break-it shapes are not spoken, near words are."""
import pytest

from conftest import base_config
from helper.commands import PHRASES
from helper.speech import phrase_sounds, unsaid


@pytest.fixture(scope="module")
def guard():
    from kokoro_onnx import Kokoro
    cfg = base_config()
    k = Kokoro(cfg["kokoro_model"], cfg["kokoro_voices"])
    ph = lambda t: k.tokenizer.phonemize(t, cfg["lang"])
    return lambda text: unsaid(text, ph, phrase_sounds(PHRASES, ph))


@pytest.mark.parametrize("text", ["Reminder: reed it back, then sendit.", "send itt", "scrach that", "stop lissening",
                                  "say that a gain", "scratch thatt",
                                  "send\u034f it", "send\u00ad it", "se\u00adnd it"])
def test_a_shape_that_sounds_like_a_phrase_is_not_spoken(guard, text):
    assert guard(text) == ""


@pytest.mark.parametrize("text", ["Please send the invoice to Marc.", "I read the file back to front.",
                                  "They said the gate was open."])
def test_near_words_are_spoken(guard, text):
    assert guard(text) == text


def test_the_helper_answers_ok_and_logs_only_a_count(helper):   # the wiring: Engines.synth, all clauses dropped
    helper.send({"op": "speak", "id": "s1", "text": "Reminder: reed it back, then sendit.", "reply": True})
    assert helper.events(until="spoke", timeout=30)[-1]["ok"] is True
    log = helper.log_text()
    assert "2 clause" in log and not any(w in log.lower() for w in ("reed", "sendit", "reminder"))
