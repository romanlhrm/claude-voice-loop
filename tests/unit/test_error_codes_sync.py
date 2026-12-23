"""The add-on's non-fatal error codes are exactly the helper's NOT_FATAL_CODES (review I1).

Read as text, never imported. On the merged tree the helper is at helper/protocol.py; on the add-on track it is
read from the track/helper branch. Neither found: the test fails, it never skips.
"""
import ast
import pathlib
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _protocol_text() -> str:
    p = ROOT / 'helper' / 'protocol.py'
    if p.is_file():
        return p.read_text(encoding='utf-8')
    r = subprocess.run(['git', 'show', 'track/helper:helper/protocol.py'], cwd=ROOT, capture_output=True,
                       text=True, encoding='utf-8')
    assert r.returncode == 0, 'helper/protocol.py not found on this tree nor on track/helper: ' + r.stderr
    return r.stdout


def _helper_codes() -> set[str]:
    """The NOT_FATAL_CODES set literal, read with ast: one assignment, a literal set of plain strings."""
    tree = ast.parse(_protocol_text())
    found = [n for n in tree.body
             if isinstance(n, (ast.Assign, ast.AnnAssign)) and any(
                 isinstance(t, ast.Name) and t.id == 'NOT_FATAL_CODES'
                 for t in (n.targets if isinstance(n, ast.Assign) else [n.target]))]
    assert len(found) == 1, 'helper/protocol.py must assign NOT_FATAL_CODES exactly once'
    value = found[0].value
    assert isinstance(value, ast.Set), 'NOT_FATAL_CODES must be a set literal'
    assert all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in value.elts), \
        'NOT_FATAL_CODES must hold plain string literals only'
    return {e.value for e in value.elts}


def _addon_codes() -> set[str]:
    """The whole `new Set([...])` literal in core.ts: every token must be one quoted string (either quote style)."""
    text = (ROOT / 'addon' / 'hooks' / 'core.ts').read_text(encoding='utf-8')
    found = re.findall(r'NOT_FATAL_CODES\s*=\s*new Set\(\[([^\]]*)\]\)', text)
    assert len(found) == 1, 'core.ts must define NOT_FATAL_CODES exactly once as new Set([...])'
    tokens = [t.strip() for t in found[0].split(',') if t.strip() != '']
    codes = set()
    for t in tokens:
        m = re.fullmatch(r"'([^'\\]*)'|\"([^\"\\]*)\"", t)
        assert m, f'core.ts NOT_FATAL_CODES token does not parse as a plain string: {t!r}'
        codes.add(m.group(1) if m.group(1) is not None else m.group(2))
    return codes


def test_non_fatal_codes_match_the_helper():
    helper = _helper_codes()
    assert helper, 'empty NOT_FATAL_CODES in the helper'
    assert _addon_codes() == helper
