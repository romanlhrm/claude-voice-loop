from helper.speech import chunks


def test_nothing_is_cut():  # R3
    text = " ".join(f"Sentence number {i} is here." for i in range(60))  # about 1,700 characters
    assert " ".join(chunks(text)) == text and all(len(c) <= 300 for c in chunks(text))


def test_one_long_sentence_is_split_not_dropped():
    s = "word " * 200
    assert "".join(chunks(s)).replace(" ", "") == s.replace(" ", "")
    assert all(len(c) <= 300 for c in chunks(s))
    assert len(chunks(s)) > 1


def test_long_sentence_prefers_comma():
    s = ("alpha " * 30).strip() + ", " + ("beta " * 30).strip() + "."
    out = chunks(s, 200)
    assert out[0].endswith(",") and " ".join(out) == s


def test_whitespace_normalised_and_empty():
    assert chunks("Hi there.\n\n  Next   one?") == ["Hi there.", "Next one?"]
    assert chunks("   ") == []


def test_unbroken_run_is_hard_split_not_dropped():
    s = "x" * 700
    out = chunks(s)
    assert "".join(out) == s and all(len(c) <= 300 for c in out)
