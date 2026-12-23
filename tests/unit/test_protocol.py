import json

from helper.protocol import decode, encode


def test_decode_rejects_junk():
    assert decode("not json") is None and decode('{"op":"launch"}') is None and decode("[]") is None
    assert decode('{"op":"speak","id":"s1","text":"hi","reply":true}') == {"op": "speak", "id": "s1", "text": "hi", "reply": True}


def test_encode_is_one_line_of_utf8():
    line = encode("text", seq=1, text="Envía\nel informe")
    assert "\n" not in line and json.loads(line)["text"] == "Envía\nel informe"
    assert json.loads(line)["ev"] == "text"


def test_the_three_new_fatal_codes_are_listed():                  # M-1
    from helper.protocol import FATAL_CODES, NOT_FATAL_CODES
    assert {"no_speaker", "helper_crashed", "load_failed", "model_missing"} <= FATAL_CODES
    assert FATAL_CODES.isdisjoint(NOT_FATAL_CODES) and "tts_failed" in NOT_FATAL_CODES


def test_every_error_code_the_helper_can_send_is_listed():        # M-1: no code outside the list
    import re
    from pathlib import Path
    from helper.protocol import FATAL_CODES, NOT_FATAL_CODES
    src = {n: (Path(__file__).parents[2] / "helper" / n).read_text(encoding="utf-8") for n in ("main.py", "engines.py", "loop.py")}
    used = set(re.findall(r'(?:fatal|EngineError)\(\s*"(\w+)"', src["main.py"] + src["engines.py"]))
    used |= set(re.findall(r'code="(\w+)"', src["loop.py"]))
    assert {"no_speaker", "helper_crashed", "load_failed"} <= used and used <= FATAL_CODES | NOT_FATAL_CODES
