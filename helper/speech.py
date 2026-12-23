"""Split text into speakable chunks. Nothing is dropped (R3), except a clause that sounds like
a command phrase (S-B1, `unsaid`)."""
import logging
import re

log = logging.getLogger("voice.helper.speech")

_SENT = re.compile(r"(?<=[.!?])\s+")


def _split_long(s: str, max_chars: int) -> list[str]:
    out = []
    while len(s) > max_chars:
        window = s[: max_chars + 1]
        cut = window.rfind(", ", 0, max_chars)
        if cut != -1:
            cut += 1  # keep the comma with the left part
        else:
            cut = window.rfind(" ", 0, max_chars + 1)
            if cut <= 0:
                cut = max_chars  # unbroken run: hard split, never drop
        out.append(s[:cut].strip())
        s = s[cut:].strip()
    if s:
        out.append(s)
    return out


_PUNCT = re.compile(r"[.,!?;]")


def fit(text: str, phonemize, limit: int = 500) -> list[str]:
    """P3: Kokoro splits a chunk's phonemes only at .,!?; and fails on a part over 510 phonemes
    (digits spelled out make 300 characters reach 700). Halve the text at the space nearest its
    middle until every part of every piece, phonemized by the engine's own `phonemize`, is at
    most `limit` long. Nothing is dropped; an unbroken run is cut in the middle."""
    if len(text) < 2 or max(len(p.strip()) for p in _PUNCT.split(phonemize(text))) <= limit:
        return [text]
    mid = len(text) // 2
    spaces = [i for i, c in enumerate(text) if c == " "]
    cut = min(spaces, key=lambda i: abs(i - mid)) if spaces else mid
    left, right = text[:cut].strip(), text[cut:].strip()
    if not left or not right:
        left, right = text[:mid], text[mid:]
    return fit(left, phonemize, limit) + fit(right, phonemize, limit)


_NOT_PHONE = re.compile(r"[ˈˌː\W_]")
_FOLDS = (("eɪ", "ɛ"), ("θ", "ð"), ("ɐ", "ə"))   # near sounds folded together, the multi-character one first


def phones(text: str, phonemize) -> str:
    """S-B1: the one phoneme normal form, for the phrases and the clauses alike: the engine's
    phonemes without stress or length marks, spaces or punctuation, then `_FOLDS`."""
    p = _NOT_PHONE.sub("", phonemize(text))
    for a, b in _FOLDS:
        p = p.replace(a, b)
    return p


def phrase_sounds(phrases: dict[str, list[str]], phonemize) -> list[str]:
    return [phones(p, phonemize) for ps in phrases.values() for p in ps]


def unsaid(text: str, phonemize, sounds: list[str]) -> str:
    """S-B1: drop each clause (cut after .,!?; like Kokoro) whose phonemes contain a command
    phrase's, so the voice never says one by sound. A phonemize failure raises: nothing is
    spoken. The log holds the count only, never the words."""
    cuts = [0] + [m.end() for m in _PUNCT.finditer(text)] + [len(text)]
    kept, dropped = [], 0
    for c in (text[a:b] for a, b in zip(cuts, cuts[1:])):
        if c.strip() and any(s in phones(c, phonemize) for s in sounds):
            dropped += 1
        else:
            kept.append(c)
    if dropped:
        log.info("%d clause(s) not spoken: they sound like a command phrase", dropped)
    return "".join(kept).strip()


def chunks(text: str, max_chars: int = 300) -> list[str]:
    text = " ".join(text.split())
    out: list[str] = []
    for sent in _SENT.split(text):
        if sent:
            out.extend(_split_long(sent, max_chars))
    return out
