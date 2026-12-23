"""Two things have one definition each (Task 11 step 1; EVALS single-definition, Task 10 m7).

1. Every command phrase of phrases.json lives only in phrases.json: no source file under helper/ or addon/hooks/
   carries one (tests and the generated test-data file phrase_data.ts are not source).
2. The marker « Aloud: » appears in no source file but addon/hooks/core.ts.
Read as text, never imported.
"""
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
PHRASE_DIRS = ('helper', 'addon/hooks')
MARKER_DIRS = ('helper', 'addon', 'launcher')
SOURCE_SUFFIXES = {'.py', '.ts', '.json', '.cmd', '.ps1', '.sh', '.js', '.md'}
MARKER_HOME = 'addon/hooks/core.ts'
# Known, ruled-in-place copies: three on-screen notes in core.ts that spell a phrase inside a string (pinned by
# core.test.ts). Comments are not definitions and are stripped; these exact literals are the only strings allowed.
# They go to Task 11 step 3 (review) as a finding: a phrase remapped in phrases.json leaves these notes stale.
KNOWN_NOTES = (
    "'the last \u00ab send it \u00bb did not finish: check the box'",
    "'not done: the last \u00ab send it \u00bb is still clearing the box'",
    "'not done: \u00ab scratch that \u00bb is still clearing the box'",
)
COMMENT = re.compile(r'(^|\s)(//|#).*$', re.M)


def is_source(path: pathlib.Path) -> bool:
    rel = path.relative_to(ROOT).as_posix()
    if path.suffix not in SOURCE_SUFFIXES or '__pycache__' in rel or '/types/' in rel:
        return False
    # tests are excluded; phrase_data.ts is generated TEST DATA from phrases.json (its own header says so)
    return not (path.name.startswith('test_') or '.test.' in path.name or path.name == 'phrase_data.ts')


def sources(dirs):
    return [p for d in dirs for p in sorted((ROOT / d).rglob('*')) if p.is_file() and is_source(p)]


def phrases():
    data = json.loads((ROOT / 'phrases.json').read_text(encoding='utf-8'))
    return sorted({p.strip().lower() for lst in data.values() for p in lst if p.strip()})


def test_phrases_json_is_nonempty_and_the_scan_sees_source():
    assert len(phrases()) >= 6
    names = [p.relative_to(ROOT).as_posix() for p in sources(PHRASE_DIRS)]
    assert 'helper/commands.py' in names and 'addon/hooks/register.ts' in names, names


def phrase_hits(text):
    """Phrases spelled in `text` (comments and the known notes already stripped): the words in order, separated by
    anything but a letter or digit, or by a regex's `\\s` (K10: `re.compile(r'send\\s+it')` counts)."""
    text = text.lower()
    return [ph for ph in phrases()
            if re.search(r'(?<![a-z0-9])' + r'(?:[^a-z0-9]|\\s)+'.join(map(re.escape, ph.split())) + r'(?![a-z0-9])', text)]


def test_a_phrase_written_as_a_regex_counts():  # K10
    assert phrase_hits("SEND = re.compile(r'send\\s+it', re.I)") == ['send it']
    assert phrase_hits("PAUSE = /stop\\s*listening/i") == ['stop listening']
    assert phrase_hits("const s = 'sender items'") == []


def test_no_command_phrase_is_defined_in_helper_or_hooks_source():
    hits = []
    for path in sources(PHRASE_DIRS):
        text = COMMENT.sub('', path.read_text(encoding='utf-8'))
        for note in KNOWN_NOTES:
            text = text.replace(note, '')
        hits += [f'{path.relative_to(ROOT).as_posix()}: {ph!r}' for ph in phrase_hits(text)]
    assert hits == [], 'a command phrase is spelled outside phrases.json: ' + '; '.join(hits)


def test_the_aloud_marker_is_in_core_ts_only():
    names = {p.relative_to(ROOT).as_posix() for p in sources(MARKER_DIRS)}
    assert MARKER_HOME in names
    hits = [n for n in sorted(names) if n != MARKER_HOME and 'Aloud:' in (ROOT / n).read_text(encoding='utf-8')]
    assert hits == [], 'the marker « Aloud: » appears outside core.ts: ' + '; '.join(hits)
    assert 'Aloud:' in (ROOT / MARKER_HOME).read_text(encoding='utf-8')


def test_phonemes_are_normalised_in_speech_py_only():  # S-B1: one normal form for the phrase sounds and the clause sounds
    marks = re.compile('[\u02c8\u02cc\u02d0]')  # the stress and length marks the normal form drops
    hits = [n for n in sorted(p.relative_to(ROOT).as_posix() for p in sources(PHRASE_DIRS))
            if marks.search((ROOT / n).read_text(encoding='utf-8'))]
    assert hits == ['helper/speech.py'], hits
    speech = (ROOT / 'helper/speech.py').read_text(encoding='utf-8')
    assert len(marks.findall(speech)) == 3 and speech.count('def phones(') == 1
