"""E10 (d), the launcher-text check, on files: the real launcher passes; a copy missing a `set` line, a
`setlocal`, the `%*` or the `claude` line fails."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'evals'))
import e10_isolation as e10  # noqa: E402

REAL = Path(__file__).resolve().parents[2] / 'launcher' / 'claude-voice.cmd'


def copy(tmp_path, drop=None, text=None):
    lines = REAL.read_text(encoding='utf-8').splitlines()
    out = tmp_path / 'launcher.cmd'
    out.write_text(text if text is not None else '\n'.join(l for l in lines if not (drop and drop in l)), encoding='utf-8')
    return out


def test_the_real_launcher_passes():
    assert e10.check_d(REAL)[0] is True


def test_each_missing_piece_fails(tmp_path):
    for drop in ('set VOICE_LOOP_HELPER=', 'set ANTHROPIC_API_KEY=', 'set VOICE_LOOP_TEST=', 'set VOICE_LOOP_AUDIO_DIR=',
                 'set VOICE_LOOP_EVENT_LOG=', 'setlocal', 'claude --plugin-dir'):
        assert e10.check_d(copy(tmp_path, drop))[0] is False, drop


def test_a_clear_after_the_claude_line_does_not_count(tmp_path):
    text = '@echo off\nsetlocal\nclaude --plugin-dir x %*\nset VOICE_LOOP_HELPER=\n'
    assert e10.check_d(copy(tmp_path, text=text))[0] is False


def test_a_missing_file_fails(tmp_path):
    assert e10.check_d(tmp_path / 'nope.cmd')[0] is False


def test_a_variable_set_again_after_the_clears_fails(tmp_path):
    # I4: the row's named failure, a launcher that leaves a VOICE_LOOP_* variable set
    text = REAL.read_text(encoding='utf-8').replace('claude --plugin-dir', 'set VOICE_LOOP_TEST=1\r\nclaude --plugin-dir')
    assert e10.check_d(copy(tmp_path, text=text))[0] is False
    text = REAL.read_text(encoding='utf-8').replace('set VOICE_LOOP_HELPER=', 'set VOICE_LOOP_HELPER= ')
    assert e10.check_d(copy(tmp_path, text=text))[0] is False  # a trailing space is a one-space value in cmd


def test_any_extra_or_changed_line_fails(tmp_path):
    base = REAL.read_text(encoding='utf-8')
    assert e10.check_d(copy(tmp_path, text=base.replace('setlocal', 'setlocal\r\nset FOO=1')))[0] is False
    assert e10.check_d(copy(tmp_path, text=base.replace('--plugin-dir', '--plugin-dir x --plugin-dir')))[0] is False
    assert e10.check_d(copy(tmp_path, text=base.replace('@echo off', '@echo on')))[0] is False
    assert e10.check_d(copy(tmp_path, text=base.rstrip('\r\n') + '\r\nset FOO=1\r\n'))[0] is False  # K11 M2: after claude


def test_the_f_control_is_blind_unless_the_marker_is_written_and_test_mode_shows():
    import pytest
    e10.control_verdict(True, True)
    for marker, mode in ((False, True), (True, False), (False, False)):
        with pytest.raises(e10.lc.BenchInvalid):
            e10.control_verdict(marker, mode)


def test_check_d_does_not_depend_on_the_checkout_path(monkeypatch):
    # N2: the expected claude line is the launcher's literal text, so a worktree or sessions-store checkout still passes
    monkeypatch.setattr(e10, 'REPO', Path('D:/elsewhere/checkout'))
    assert e10.check_d(REAL)[0] is True
    assert e10.expected_launcher_lines()[-1] == r'for %%I in ("%~dp0..\addon") do claude --plugin-dir "%%~fI" %*'


def test_a_status_line_without_test_mode_is_blind():
    # N1: in the in-root control every status line starts with TEST MODE; the first one that does not ends the run
    ok = '$.ui.status (voice-loop): TEST MODE · voice starting\n'
    bad = '$.ui.status (voice-loop): voice starting\n'
    assert e10.blind_status(ok) is False
    assert e10.blind_status('nothing yet\n') is False
    assert e10.blind_status(ok + bad) is True
    assert e10.blind_status(bad) is True


def test_the_control_session_stops_at_the_first_blind_status(tmp_path, monkeypatch):
    # N1: no real helper may load: the session is stopped as soon as a status line lacks TEST MODE
    stopped = []
    (tmp_path / 'debug.log').write_text('$.ui.status (voice-loop): voice starting\n', encoding='utf-8')
    monkeypatch.setattr(e10.lc, 'start_session', lambda *a, **k: 4242)
    monkeypatch.setattr(e10.lc, 'stop', lambda pid: stopped.append(pid))
    monkeypatch.setattr(e10.lc, 'assert_no_mcp_in_debug_log', lambda d: None)
    monkeypatch.setattr(e10.lc, 'inside', lambda a, b: True)
    clock = {'t': 0.0}
    monkeypatch.setattr(e10.time, 'time', lambda: clock['t'])
    monkeypatch.setattr(e10.time, 'sleep', lambda s: clock.__setitem__('t', clock['t'] + s))
    e10._launcher_session(tmp_path, wait_for=tmp_path / 'never', seconds=45, abort_if=e10.blind_status)
    assert stopped == [4242] and clock['t'] < 10  # stopped at once, not after the 45 s


def test_a_blind_status_makes_the_control_invalid_even_if_test_mode_shows_later():
    import pytest
    log = '$.ui.status (voice-loop): voice starting\n$.ui.status (voice-loop): TEST MODE · voice on\n'
    with pytest.raises(e10.lc.BenchInvalid):
        e10.control_verdict(True, 'TEST MODE' in log and not e10.blind_status(log))


def test_check_fc_wires_the_blind_status_stop(tmp_path, monkeypatch):
    seen = {}

    def fake_session(d, wait_for=None, seconds=30, abort_if=None, voice_loop=False):
        seen['abort_if'], seen['voice_loop'] = abort_if, voice_loop
        return '$.ui.status (voice-loop): TEST MODE · voice on\n'
    monkeypatch.setattr(e10, '_launcher_session', fake_session)
    monkeypatch.setattr(e10.lc, 'new_run_dir', lambda n: tmp_path)
    import pytest
    with pytest.raises(e10.lc.BenchInvalid):  # no marker written: blind
        e10.check_fc()
    assert seen['abort_if'] is e10.blind_status
    assert seen['voice_loop'] is True  # final batch: the marker helper opens only with /voice-loop


def _fc_session(tmp_path, monkeypatch, log):
    """_launcher_session with voice_loop on a stubbed session whose debug log is `log`; returns (typed keys, stopped)."""
    typed, stopped = [], []
    (tmp_path / 'debug.log').write_text(log, encoding='utf-8')
    monkeypatch.setattr(e10.lc, 'start_session', lambda *a, **k: 4242)
    monkeypatch.setattr(e10.lc, 'stop', lambda pid: stopped.append(pid))
    monkeypatch.setattr(e10.lc, 'type_keys', lambda pid, keys: typed.append((pid, keys)) or True)
    monkeypatch.setattr(e10.lc, 'assert_no_mcp_in_debug_log', lambda d: None)
    monkeypatch.setattr(e10.lc, 'inside', lambda a, b: True)
    clock = {'t': 0.0}
    monkeypatch.setattr(e10.time, 'time', lambda: clock['t'])
    monkeypatch.setattr(e10.time, 'sleep', lambda s: clock.__setitem__('t', clock['t'] + s))
    return typed, stopped


def test_the_fc_control_types_voice_loop_once_after_the_test_mode_hint(tmp_path, monkeypatch):
    typed, stopped = _fc_session(tmp_path, monkeypatch,
                                 '$.ui.status (voice-loop): TEST MODE · voice off · /voice-loop turns voice on\n')
    e10._launcher_session(tmp_path, wait_for=tmp_path / 'never', seconds=45, abort_if=e10.blind_status, voice_loop=True)
    assert typed == [(4242, e10.lc.VOICE_ON_KEYS)] and stopped == [4242]


def test_the_fc_control_types_nothing_on_a_blind_status(tmp_path, monkeypatch):
    import pytest
    typed, stopped = _fc_session(tmp_path, monkeypatch, '$.ui.status (voice-loop): voice off · /voice-loop turns voice on\n')
    with pytest.raises(e10.lc.BenchInvalid):
        e10._launcher_session(tmp_path, wait_for=tmp_path / 'never', seconds=45, abort_if=e10.blind_status, voice_loop=True)
    assert typed == [] and stopped == [4242]


def test_the_launcher_clears_exactly_the_voice_loop_variables_the_addon_names():
    # K13: a fifth VOICE_LOOP_* read added to the add-on must reach the launcher's clears (and E10 (d)'s VARS); any
    # VOICE_LOOP_* name in a non-test add-on source counts, a read through a constant included.
    import re
    hooks = Path(__file__).resolve().parents[2] / 'addon' / 'hooks'
    named = set()
    for f in hooks.rglob('*.ts'):
        if not f.name.endswith('.test.ts'):
            named |= set(re.findall(r'VOICE_LOOP_[A-Z0-9_]+', f.read_text(encoding='utf-8')))
    assert named == {v for v in e10.VARS if v.startswith('VOICE_LOOP_')}, named
