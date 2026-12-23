"""« A session end is in flight » has one definition (Task 8b fix round 3, G-1).

The end-token set in addon/hooks/register.ts is declared once, reset once (a new module), added to once (an end's
entry), removed from once (that end's own token), and read only by endInFlight(). Read as text, never imported.
"""
import pathlib
import re

SRC = pathlib.Path(__file__).resolve().parents[2] / 'addon' / 'hooks' / 'register.ts'
ALLOWED = {
    'declared': 'let endTokens = new Set<number>()',
    'reset': 'endTokens = new Set<number>()',
    'added': 'endTokens.add(id)',
    'removed': 'endTokens.delete(id)',
    'read': 'const endInFlight = (): boolean => endTokens.size > 0',
}


def test_the_end_tokens_are_read_only_through_end_in_flight():
    lines = [(n, line.strip()) for n, line in enumerate(SRC.read_text(encoding='utf-8').splitlines(), 1)
             if re.search(r'\bendTokens\b', line)]
    seen = {kind: [n for n, text in lines if text == want] for kind, want in ALLOWED.items()}
    others = [f'register.ts:{n}: {text}' for n, text in lines if text not in ALLOWED.values()]
    assert others == [], 'the end-token set is used outside its five allowed lines: ' + '; '.join(others)
    assert {kind: len(ns) for kind, ns in seen.items()} == {kind: 1 for kind in ALLOWED}, seen
