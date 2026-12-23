"""Final batch item 5: voice starts only with /voice-loop, so a live driver types it once the session is up in test
mode and waits for voice on before its first step (evals/live_common.py voice_on). Stub harness: no session, no keys."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'evals'))
import live_common as lc  # noqa: E402

HINT = '[DEBUG] $.ui.status (voice-loop): TEST MODE · voice off · /voice-loop turns voice on · not checked on this version\n'
RUN = {'t': 1, 'kind': 'event', 'name': 'command.run', 'args': ''}
READY = {'t': 2, 'kind': 'event', 'name': 'helper.line', 'line': {'ev': 'ready', 'protocol': 1, 'load_s': 0, 'rss_mb': 0}}


@pytest.fixture
def run(tmp_path, monkeypatch):
    typed = []
    clock = {'t': 0.0}
    monkeypatch.setattr(lc, 'type_keys', lambda pid, keys: typed.append((pid, keys)) or True)
    monkeypatch.setattr(lc.time, 'time', lambda: clock['t'])
    monkeypatch.setattr(lc.time, 'sleep', lambda s: clock.__setitem__('t', clock['t'] + s))

    def setup(log=HINT, events=()):
        (tmp_path / 'debug.log').write_text(log, encoding='utf-8')
        (tmp_path / 'events.jsonl').write_text(''.join(json.dumps(e) + '\n' for e in events), encoding='utf-8')
        return typed
    return setup


def test_voice_on_types_once_after_the_hint_and_writes_the_flag_on_ready(run, tmp_path):
    typed = run(events=[RUN, READY])
    lc.voice_on(tmp_path, 4242)
    assert typed == [(4242, ['text:/voice-loop', 'enter'])]
    assert (tmp_path / lc.VOICE_FLAG).exists()


def test_a_ready_line_before_the_command_is_not_voice_on(run, tmp_path):
    typed = run(events=[READY, RUN])
    with pytest.raises(lc.BenchInvalid, match='voice did not come on'):
        lc.voice_on(tmp_path, 4242)
    assert len(typed) == 1 and not (tmp_path / lc.VOICE_FLAG).exists()  # typed once: /voice-loop is a toggle


def test_a_status_command_is_not_the_typed_voice_loop(run, tmp_path):
    run(events=[dict(RUN, args='status'), READY])
    with pytest.raises(lc.BenchInvalid):
        lc.voice_on(tmp_path, 4242)


def test_no_hint_types_nothing_and_is_bench_invalid(run, tmp_path):
    typed = run(log='[DEBUG] nothing yet\n', events=[RUN, READY])
    with pytest.raises(lc.BenchInvalid, match='not typed'):
        lc.voice_on(tmp_path, 4242)
    assert typed == []


def test_a_status_without_test_mode_types_nothing(run, tmp_path):
    typed = run(log='[DEBUG] $.ui.status (voice-loop): voice off · /voice-loop turns voice on\n' + HINT, events=[RUN, READY])
    with pytest.raises(lc.BenchInvalid, match='TEST MODE'):
        lc.voice_on(tmp_path, 4242)
    assert typed == []


def test_keys_that_cannot_be_typed_are_bench_invalid(run, tmp_path, monkeypatch):
    run(events=[RUN, READY])
    monkeypatch.setattr(lc, 'type_keys', lambda pid, keys: False)
    with pytest.raises(lc.BenchInvalid, match='could not be typed'):
        lc.voice_on(tmp_path, 4242)


def test_user_prompts_leaves_out_a_typed_voice_loop_row():
    # the row shapes of a real bench transcript (8b-headless-clear, 18 Dec): the caveat is isMeta, the command row is not
    caveat = {'type': 'user', 'isMeta': True, 'message': {'content': '<local-command-caveat>The command below was run directly in Claude Code…</local-command-caveat>'}}
    cmd = {'type': 'user', 'message': {'content': '<command-name>/voice-loop</command-name>\n            <command-message>voice-loop</command-message>\n            <command-args></command-args>'}}
    other = {'type': 'user', 'message': {'content': '<command-name>/clear</command-name>\n            <command-message>clear</command-message>\n            <command-args></command-args>'}}
    prompt = {'type': 'user', 'message': {'content': 'Reply with the single word one.'}}
    assert lc.user_prompts([caveat, cmd, prompt]) == ['Reply with the single word one.']
    assert lc.user_prompts([other]) == [other['message']['content']]  # only the /voice-loop row is left out
