import json

import pytest

from helper.commands import PHRASES, Parsed, parse_utterance, words

CASES = [
    ("Send it.", "", "send"),
    ("Create a file called hello. Send it!", "Create a file called hello.", "send"),
    ("send it", "", "send"),
    ("Envía el informe a Marc. Send it.", "Envía el informe a Marc.", "send"),
    ("Tell him to send it.", "Tell him to", "send"),  # accepted limit, spec 7.3
    ("Please send it to Marc", "Please send it to Marc", None),
    ("Sand it.", "Sand it.", None),
    ("Send it yeah", "Send it yeah", None),
    ("I want to look into. Scratch that.", "I want to look into.", "scratch"),
    ("Read it back.", "", "readback"),
    ("Stop listening.", "", "pause"),
    ("I said stop listening", "I said stop listening", None),  # whole utterance only
    ("Say that again.", "", "repeat"),
    ("   ", "", None),
]


CASES += [
    ('He said "hello" send it', 'He said "hello"', "send"),  # closing quote is kept
    ("the dogs' send it", "the dogs'", "send"),  # so is an apostrophe
    ("foo `send` it", "foo", "send"),  # markup glued to the phrase is dropped
    ("Start listening", "Start listening", None),  # resume is dictation while listening
    ("Stop listening please", "Stop listening please", None),  # not a pause
]


@pytest.mark.parametrize("said,text,cmd", CASES)
def test_parse(said, text, cmd):
    assert parse_utterance(said, paused=False) == Parsed(text, cmd)


def test_paused_hears_only_resume():
    assert parse_utterance("Send it.", paused=True) == Parsed("", None)
    assert parse_utterance("Create a file.", paused=True) == Parsed("", None)
    assert parse_utterance("Start listening.", paused=True) == Parsed("", "resume")


@pytest.mark.parametrize("case", json.load(open("tests/phrase_cases.json", encoding="utf-8")))
def test_shared_phrase_cases(case):  # D16: same file as the add-on's scrub test
    cmd = case["phrase"]
    got = parse_utterance(case["text"], paused=(cmd == "resume"))
    assert got.cmd == cmd
    # what remains is exactly the words before the phrase (nothing, for most cases)
    tw = words(case["text"])
    assert words(got.text) == tw[: len(tw) - len(words(PHRASES[cmd][0]))]


def test_words_is_the_one_normal_form():
    assert words("Send, it.") == ["send", "it"]
    assert words("send_it") == ["send", "it"]
    assert words("Envía 2 files") == ["envía", "2", "files"]


def test_phrases_loaded_from_repo_file():
    assert PHRASES["send"] == ["send it"]
    assert set(PHRASES) == {"send", "scratch", "readback", "pause", "resume", "repeat"}
