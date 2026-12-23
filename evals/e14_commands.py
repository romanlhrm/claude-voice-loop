"""E14 (Task 10): each command gives its sound or line; « say that again » repeats the last spoken reply, not
« Permission needed »; « read it back » is a command line the add-on answers by speaking the box, and sends nothing.

A real helper (Parakeet, Silero, Kokoro) on test audio, as tests/integration does: its own lock and log folder, the
audio folder instead of the mic. Plays sound (the speaks and the tones).
  1. « Send it. » / « Scratch that. » / « Read it back. » each give their `cmd` line and no `text` line.
  2. « Stop listening. » gives the paused state, « Start listening. » the listening state; text said while paused is
     dropped (the pause is real).
  3. speak(reply: true, a long text), speak(reply: false, « Permission needed. »), then « Say that again. »: a third
     speaking run whose length (from the helper's own `state` lines, speaking until the gate reopens) matches the first
     and not the second.
Exit 0 = pass, 1 = fail, 2 = the helper never got ready (infrastructure).
"""
import sys
import tempfile
import json
from pathlib import Path

import live_common as lc

sys.path.insert(0, str(lc.REPO / 'tests' / 'integration'))
sys.path.insert(0, str(lc.REPO / 'tests' / 'fixtures'))
# Loaded by path: under pytest a module named `conftest` (tests/unit's) may already be imported.
import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location('integration_conftest', lc.REPO / 'tests' / 'integration' / 'conftest.py')
_ic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_ic)
H, base_config = _ic.H, _ic.base_config

LONG = 'One two three four five six seven eight nine ten.'
SHORT = 'Permission needed.'


def speaking_runs(h):
    """(start, end) in seconds of each run of `state: speaking` up to the next other state, from the helper's own lines."""
    runs, start = [], None
    for ev, t in zip(h.history, h._times):
        if ev.get('ev') != 'state':
            continue
        if ev['state'] == 'speaking' and start is None:
            start = t
        elif ev['state'] != 'speaking' and start is not None:
            runs.append((start, t))
            start = None
    return runs


def lines(h, since):
    return [(e['ev'], e.get('name') or e.get('state')) for e in h.history[since:] if e.get('ev') in ('text', 'cmd', 'state')]


def main():
    d = Path(tempfile.mkdtemp(prefix='e14-'))
    cfg = base_config()
    cfg['lock_path'], cfg['log_dir'] = str(d / 'mic.lock'), str(d / 'logs')
    (d / 'audio').mkdir()
    (d / 'config.json').write_text(json.dumps(cfg), encoding='utf-8')
    h = H([cfg['python'], '-u', '-m', 'helper.main', '--config', str(d / 'config.json'), '--audio-dir', str(d / 'audio')],
          cfg['lock_path'], cfg['log_dir'], d / 'audio')
    problems, ready = [], False
    try:
        h.events(until='ready', timeout=120)
        ready = True
        # 1. the three trailing commands
        for phrase, name in (('Send it.', 'send'), ('Scratch that.', 'scratch'), ('Read it back.', 'readback')):
            start = len(h.history)
            h.say(phrase)
            h.events(until=lambda e, n=name: e.get('ev') == 'cmd' and e.get('name') == n, timeout=60)
            got = [x for x in lines(h, start) if x[0] in ('text', 'cmd')]
            print(f'e14: {phrase!r} -> {got}')
            if got != [('cmd', name)]:
                problems.append(f'{phrase!r} gave {got}, wanted [cmd {name}]')
        # 2. pause and resume
        h.say('Stop listening.')
        h.events(until=lambda e: e.get('ev') == 'state' and e.get('state') == 'paused', timeout=60)
        start = len(h.history)
        h.say('This should never be heard.')
        h.say('Start listening.')
        h.events(until=lambda e: e.get('ev') == 'state' and e.get('state') == 'listening', timeout=60)
        heard = [x for x in lines(h, start) if x[0] in ('text', 'cmd')]
        print(f'e14: paused, then resumed; lines while paused/resume: {heard}')
        if heard:
            problems.append(f'text or a command left the helper while paused: {heard}')
        # 3. say that again
        h.send({'op': 'speak', 'id': 's1', 'text': LONG, 'reply': True})
        h.events(until=lambda e: e.get('ev') == 'spoke' and e.get('id') == 's1', timeout=60)
        h.events(until=lambda e: e.get('ev') == 'state' and e.get('state') == 'listening', timeout=60)  # a separate run
        h.send({'op': 'speak', 'id': 's2', 'text': SHORT, 'reply': False})
        h.events(until=lambda e: e.get('ev') == 'spoke' and e.get('id') == 's2', timeout=60)
        h.events(until=lambda e: e.get('ev') == 'state' and e.get('state') == 'listening', timeout=60)
        h.say('Say that again.')
        h.events(until=lambda e: e.get('ev') == 'state' and e.get('state') == 'speaking', timeout=60)
        h.events(until=lambda e: e.get('ev') == 'state' and e.get('state') == 'listening', timeout=60)
        runs = [b - a for a, b in speaking_runs(h)]
        # the pause's tone and the commands' tones are not `state` lines, so runs are the speaks, in order
        print(f'e14: speaking runs (s): {[round(r, 2) for r in runs]}')
        t0 = h._times[0]
        print('e14: states:', [(round(t - t0, 2), e['state']) for e, t in zip(h.history, h._times) if e.get('ev') == 'state'])
        print('e14: spoke:', [(round(t - t0, 2), e.get('id'), e.get('ok'), e.get('stopped')) for e, t in zip(h.history, h._times) if e.get('ev') == 'spoke'])
        if len(runs) < 3:
            problems.append(f'wanted 3 speaking runs (long reply, short non-reply, repeat), got {len(runs)}')
        else:
            first, second, third = runs[-3:]
            if abs(third - first) > max(0.5, 0.2 * first):
                problems.append(f'the repeat ran {third:.2f} s, the first reply {first:.2f} s')
            if abs(third - second) <= abs(third - first):
                problems.append(f'the repeat ({third:.2f} s) is no nearer the reply ({first:.2f} s) than « Permission needed » ({second:.2f} s)')
        text_lines = [e for e in h.history if e.get('ev') == 'text']
        if text_lines:
            problems.append(f'text lines appeared: {text_lines}')
    except AssertionError as e:
        if not ready:  # K14: a helper that never got ready is no evidence either way
            print(f'e14: the helper never got ready: {e}')
            lc.log_run('e14', None, f'helper never ready: {e}')
            print('E14 BENCH INVALID (neither pass nor fail)')
            return 2
        problems.append(f'timed out: {e}')
    finally:
        h.stop()
    for p in problems:
        print(f'e14: FAIL {p}')
    lc.log_run('e14', not problems, f'helper on test audio; claude={lc.subprocess.run(["claude", "--version"], capture_output=True, text=True).stdout.split()[0]}')
    print('E14 PASS' if not problems else 'E14 FAIL')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
