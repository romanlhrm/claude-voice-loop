"""Command phrases. The one Python reader of phrases.json and the one normal form (D16)."""
import json
import re
from dataclasses import dataclass
from pathlib import Path

PHRASES: dict[str, list[str]] = json.loads(
    (Path(__file__).parents[1] / "phrases.json").read_text(encoding="utf-8"))

_WORD = re.compile(r"[^\W_]+")
# pause, resume and repeat must be the whole utterance; the rest end an utterance
_TRAILING = ("send", "scratch", "readback")


_OPENERS = "`*_\"'([{"


def _spans(text: str) -> list[tuple[str, int]]:
    """The one normal form: (word, start) for each run of letters and digits, lower-cased."""
    return [(m.group(0).lower(), m.start()) for m in _WORD.finditer(text)]


def words(text: str) -> list[str]:
    return [w for w, _ in _spans(text)]


@dataclass(frozen=True)
class Parsed:
    text: str
    cmd: str | None


def _phrase_words(cmd: str) -> list[list[str]]:
    return [words(p) for p in PHRASES[cmd]]


def parse_utterance(transcript: str, paused: bool) -> Parsed:
    spans = _spans(transcript)
    ws = [w for w, _ in spans]
    if paused:  # paused hears only the resume phrase, as the whole utterance
        if any(ws == p for p in _phrase_words("resume")):
            return Parsed("", "resume")
        return Parsed("", None)
    for cmd in ("pause", "repeat"):  # resume is not a command while listening
        if any(ws == p for p in _phrase_words(cmd)):
            return Parsed("", cmd)
    for cmd in _TRAILING:
        for p in _phrase_words(cmd):
            n = len(p)
            if n and len(ws) >= n and ws[-n:] == p:
                head = transcript[:spans[-n][1]]
                if head and not head[-1].isspace():  # markup glued to the phrase opens it
                    head = head.rstrip(_OPENERS)
                return Parsed(head.rstrip(), cmd)
    return Parsed(transcript.strip(), None)
