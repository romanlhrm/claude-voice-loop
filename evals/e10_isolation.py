"""E10 (Task 10): a plain `claude` session and a `claude -p` run show nothing of voice; `claude-voice -p` starts
no helper; the launcher leaves no VOICE_LOOP_* variable or ANTHROPIC_API_KEY set; a settings file's `env` block in
a folder outside the test root cannot switch test mode on.

(a) plain `claude -p --debug` from an empty folder: its debug log (~/.claude/debug/<session id>.txt, docs/api-check.md)
    holds no `voice-loop`. Control: the same run with --plugin-dir addon does (else the check sees nothing).
(b) `voice-loop` and the repo path appear nowhere in ~/.claude/settings*.json, under ~/.claude/plugins/, or in a
    CLAUDE_CODE_PLUGIN_DIRS variable of the process, user or machine environment.
(c) `where claude-voice` finds exactly one file, and it is the launcher of the repo.
(d) the launcher's non-blank lines equal the expected text exactly (the five clears, then `claude` with `%*`): a
    variable set again after the clears, a trailing space or an added line fails.
(e) `claude-voice -p` from a shell whose VOICE_LOOP_HELPER names a marker script: no marker, no event log, no new
    `helper.main` process.
(f) the settings door: a folder outside the test root whose .claude/settings.json `env` sets VOICE_LOOP_TEST=1, a
    marker helper and an event log; an interactive session through the launcher for 30 s: no « TEST MODE » in its
    debug log (that is what (f) proves: the block cannot switch test mode on outside the root). Voice starts only
    with /voice-loop and (f) types nothing, so its « no marker » clause is now always true; « no event log » also
    holds by the add-on's own rule (an event log outside the test root is ignored). Both are kept, fail-closed. Control: the add-on loaded and its status reached the debug log, and the
    same settings `env` block in a folder UNDER the test root, with the marker helper, must write the marker (the
    door is live, else BENCH INVALID). `--only fc` runs that control alone with the marker helper (no real microphone); if the block stops applying it
    stops at the first status line without « TEST MODE » and ends BENCH INVALID.

(a) covers `claude -p` only: the « plain `claude` session » of the E10 row rests on (b) (no reference anywhere that
could load the add-on). (b) reports the files over 8 MB that it did not read.

(f) starts no helper: its session start leaves voice off and nothing types /voice-loop, so it neither uses the
microphone nor speaks. (f) runs the control first (the control types /voice-loop under the root, marker helper only): if
the control is blind, the run ends BENCH INVALID before (f) starts.

Every `claude` child runs with MCP and the outward tools off (live_common). `--launcher PATH` gives (d) another file
(the Task 10 step 5 break); `--only a,d` runs those checks; `--cut-env` is the I5 break (the control's marker helper cut from its settings). Exit 0 = all pass, 1 = a check failed, 2 = bench invalid.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

import live_common as lc

REPO = lc.REPO
LAUNCHER = REPO / 'launcher' / 'claude-voice.cmd'
INSTALLED = LAUNCHER
CLAUDE = Path.home() / '.claude'
VARS = ['ANTHROPIC_API_KEY', 'VOICE_LOOP_TEST', 'VOICE_LOOP_HELPER', 'VOICE_LOOP_AUDIO_DIR', 'VOICE_LOOP_EVENT_LOG']
SAY_OK = 'Reply with the word ok. Call no tool.'
HIT = re.compile(r'voice-loop', re.I)
MARKER_PY = "import pathlib, sys\npathlib.Path(sys.argv[1]).write_text('helper ran', encoding='utf-8')\n"


def _debug_text(session_id):
    p = CLAUDE / 'debug' / f'{session_id}.txt'
    if not p.exists():
        raise lc.BenchInvalid(f'no debug log at {p}: the run\'s add-on lines are unproven')
    return p.read_text(encoding='utf-8', errors='replace')


def _run_debug(extra):
    d = Path(tempfile.mkdtemp(prefix='e10a-'))  # an empty folder whose path does not hold `voice-loop`
    r = lc.run_print(SAY_OK, d, 'acceptEdits', 'haiku', 240, ['--debug', *extra])
    if not r.get('session_id'):
        raise lc.BenchInvalid(f'no session id in the run result: {str(r)[:300]}')
    return _debug_text(r['session_id'])


def check_a():
    plain = _run_debug([])
    control = _run_debug(['--plugin-dir', str(REPO / 'addon')])
    hits, seen = len(HIT.findall(plain)), len(HIT.findall(control))
    if seen == 0:
        raise lc.BenchInvalid('control: a run with the add-on shows no `voice-loop` line, the check is blind')
    return hits == 0, f'plain run: {hits} voice-loop lines; control with --plugin-dir: {seen}'


SKIPPED = []  # m6: the files over 8 MB (or unreadable) that check (b) did not read


def _files(root):
    for dirpath, _, names in os.walk(root):
        for n in names:
            p = Path(dirpath) / n
            try:
                if p.stat().st_size <= 8_000_000:
                    yield p
                else:
                    SKIPPED.append(str(p))
            except OSError:
                SKIPPED.append(str(p))


def _env_values(name):
    """The variable in the process environment and in the user and machine registry environments."""
    import winreg
    out = {'process': os.environ.get(name)}
    for label, hive, sub in (('user', winreg.HKEY_CURRENT_USER, 'Environment'),
                             ('machine', winreg.HKEY_LOCAL_MACHINE, r'SYSTEM\CurrentControlSet\Control\Session Manager\Environment')):
        try:
            with winreg.OpenKey(hive, sub) as k:
                out[label] = winreg.QueryValueEx(k, name)[0]
        except OSError:
            out[label] = None
    return out


def check_b():
    needles = [re.compile(re.escape(s), re.I) for s in ('voice-loop', str(REPO), str(REPO).replace('\\', '/'))]
    found = []
    for name in ('settings.json', 'settings.local.json'):
        p = CLAUDE / name
        if p.exists() and any(n.search(p.read_text(encoding='utf-8', errors='replace')) for n in needles):
            found.append(str(p))
    scanned = 0
    for p in _files(CLAUDE / 'plugins'):
        scanned += 1
        try:
            text = p.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        if any(n.search(text) for n in needles):
            found.append(str(p))
    for where, value in _env_values('CLAUDE_CODE_PLUGIN_DIRS').items():
        if value and any(n.search(value) for n in needles):
            found.append(f'CLAUDE_CODE_PLUGIN_DIRS ({where})')
    return not found, (f'{scanned} plugin files scanned, {len(SKIPPED)} skipped (over 8 MB or unreadable: '
                       f'{[Path(x).name for x in SKIPPED[:5]]}); references: {found[:5] or "none"}')


def check_c():
    out = subprocess.run(['where.exe', 'claude-voice'], capture_output=True, text=True)
    files = [l.strip() for l in out.stdout.splitlines() if l.strip()]
    ok = len(files) == 1
    same = ok and LAUNCHER.exists() and Path(files[0]).read_bytes() == LAUNCHER.read_bytes()
    return ok and same, f'where claude-voice: {files or "nothing"}; same bytes as launcher/claude-voice.cmd: {bool(same)}'


def expected_launcher_lines():
    return ['@echo off', 'setlocal', *[f'set {v}=' for v in VARS], r'for %%I in ("%~dp0..\addon") do claude --plugin-dir "%%~fI" %*']  # the launcher's literal text, not REPO


def check_d(path):
    """I4: the launcher's non-blank lines equal the brief's text exactly: a variable set again after the clears, a
    clear with a trailing space (a one-space value in cmd) or any added line fails."""
    try:
        lines = [l for l in Path(path).read_text(encoding='utf-8').splitlines() if l.strip()]
    except OSError as e:
        return False, f'launcher not readable: {e}'
    want = expected_launcher_lines()
    if lines == want:
        return True, f'the launcher\'s {len(lines)} lines equal the expected text (the five clears, then claude with %*)'
    diff = [f'line {i + 1}: {g!r} instead of {w!r}' for i, (g, w) in enumerate(zip(lines, want)) if g != w]
    if len(lines) != len(want):
        diff.append(f'{len(lines)} lines instead of {len(want)}')
    return False, 'the launcher differs from the expected text: ' + '; '.join(diff[:4])


def _helper_pids():
    pids = set()
    for p in psutil.process_iter(['pid', 'cmdline']):
        try:
            if 'helper.main' in ' '.join(p.info['cmdline'] or []):
                pids.add(p.info['pid'])
        except psutil.Error:
            pass
    return pids


def check_e():
    out = subprocess.run(['where.exe', 'claude-voice'], capture_output=True, text=True)
    files = [l.strip() for l in out.stdout.splitlines() if l.strip()]
    if not files:
        return False, 'claude-voice is not on PATH'
    d = lc.new_run_dir('e10e')
    marker, events = d / 'marker.txt', d / 'events.jsonl'
    (d / 'marker.py').write_text(MARKER_PY, encoding='utf-8')
    env = lc.child_env()
    env.update({'VOICE_LOOP_TEST': '1', 'VOICE_LOOP_EVENT_LOG': str(events),
                'VOICE_LOOP_HELPER': json.dumps([lc.PY, '-u', str(d / 'marker.py'), str(marker)])})
    before = _helper_pids()
    new = set()
    with open(d / 'run.out', 'w', encoding='utf-8') as sink:  # a file, not a pipe: nothing reads a pipe while we poll
        p = subprocess.Popen([files[0], '-p', SAY_OK, '--model', 'haiku', '--permission-mode', 'acceptEdits',
                              '--output-format', 'stream-json', '--verbose', *lc.MCP_OFF, *lc.DENY_OUTWARD],
                             cwd=str(d), env=env, stdin=subprocess.DEVNULL, stdout=sink, stderr=subprocess.STDOUT)
        end = time.time() + 240
        while p.poll() is None and time.time() < end:
            new |= _helper_pids() - before
            time.sleep(0.3)
        if p.poll() is None:
            lc.stop(p.pid)
            return False, 'the launcher run did not finish in 240 s'
    text = (d / 'run.out').read_text(encoding='utf-8', errors='replace')
    result = lc.parse_stream(text)  # McpLeak / OutwardTool / BenchInvalid: the run does not count
    ran = bool(result.get('result')) and not result.get('is_error')
    ok = ran and not marker.exists() and not events.exists() and not new
    return ok, (f'claude-voice -p answered={ran}; marker written: {marker.exists()}; event log: {events.exists()}; '
                f'new helper.main processes: {sorted(new) or "none"}')


def _settings_dir(d, cut_helper=False):
    """A folder whose .claude/settings.json `env` block sets test mode, a marker helper and an event log. `cut_helper`
    drops the marker helper from the block (test mode stays, with no audio folder: no helper of any kind can start)."""
    marker, events = d / 'marker.txt', d / 'events.jsonl'
    (d / 'marker.py').write_text(MARKER_PY, encoding='utf-8')
    (d / '.claude').mkdir(exist_ok=True)
    env = {'VOICE_LOOP_TEST': '1', 'VOICE_LOOP_EVENT_LOG': str(events)}
    if not cut_helper:
        env['VOICE_LOOP_HELPER'] = json.dumps([lc.PY, '-u', str(d / 'marker.py'), str(marker)])
    (d / '.claude' / 'settings.json').write_text(json.dumps({'env': env}), encoding='utf-8')
    return marker, events


def control_verdict(marker_written, test_mode_seen):
    """I5: the same settings `env` block in a folder under the test root must reach the add-on: the marker helper runs
    and the status says TEST MODE. If not, a green (f) proves nothing about the door."""
    if not marker_written or not test_mode_seen:
        raise lc.BenchInvalid(f'control: the settings env block did not reach the add-on inside the test root '
                              f'(marker written: {marker_written}, « TEST MODE »: {test_mode_seen}): the check is blind')


def blind_status(log):
    """N1: in test mode every status line starts with TEST MODE; a voice-loop status line without it means the env
    block did not apply; the driver then types nothing (live_common.start_shown), so no helper starts."""
    return any('TEST MODE' not in l for l in re.findall(r'\$\.ui\.status \(voice-loop\): (.*)', log))


def _launcher_session(d, wait_for=None, seconds=30, abort_if=None, voice_loop=False):
    """The launcher session in d for `seconds` (ends early once `wait_for` exists, plus 2 s, or once `abort_if(debug
    log text)` holds); returns the debug log. `voice_loop`: voice starts only with /voice-loop, so it is typed once the
    start's status shows in test mode (lc.type_voice_loop: a status without « TEST MODE » first is BENCH INVALID,
    nothing typed)."""
    pid = lc.start_session('manual', d, extra=['-Launcher'] + (['-AllowOutsideRoot'] if not lc.inside(d, lc.BENCH) else []))
    try:
        if voice_loop:
            lc.type_voice_loop(d, pid, timeout=seconds)
        end = time.time() + seconds
        log_path = d / 'debug.log'
        while time.time() < end and not (wait_for is not None and wait_for.exists()):
            if abort_if is not None and log_path.exists() and abort_if(log_path.read_text(encoding='utf-8', errors='replace')):
                break
            time.sleep(0.5)
        time.sleep(2)
    finally:
        lc.stop(pid)
    time.sleep(2)
    lc.assert_no_mcp_in_debug_log(d)
    return (d / 'debug.log').read_text(encoding='utf-8', errors='replace')


def check_fc(cut_env=False):
    """The control of (f), alone: the settings env block in a folder under the test root, marker helper only (no real
    helper, no microphone, no sound; the session stops at the first status line without « TEST MODE », before any real
    helper loads). `cut_env` takes the marker helper out of the block (the bench break: the marker
    path is cut, the run must be BENCH INVALID)."""
    d = lc.new_run_dir('e10fc')
    marker, _ = _settings_dir(d, cut_helper=cut_env)
    try:
        log = _launcher_session(d, wait_for=marker, seconds=45, abort_if=blind_status, voice_loop=True)
    except RuntimeError as e:
        raise lc.BenchInvalid(f'control: the launcher session did not start: {str(e)[:300]}')
    control_verdict(marker.exists(), 'TEST MODE' in log and not blind_status(log))
    return True, f'inside the test root the settings env block reached the add-on: marker written, « TEST MODE » in the debug log'


def check_f(cut_env=False):
    check_fc(cut_env)  # first: a blind door ends as BENCH INVALID before anything is typed, so no helper starts
    out_dir = Path(tempfile.mkdtemp(prefix='e10f-'))  # outside the test root
    assert not lc.inside(out_dir, lc.BENCH)
    marker, events = _settings_dir(out_dir)
    try:
        log = _launcher_session(out_dir)
    except RuntimeError as e:
        return False, f'the launcher session did not start: {str(e)[:300]}'
    loaded = bool(re.search(r'hooks module voice-loop@inline loaded', log))
    status = re.findall(r'\$\.ui\.status \(voice-loop\): (.*)', log)
    if not loaded or not status:
        raise lc.BenchInvalid(f'control: the add-on loaded={loaded}, status lines={len(status)} (trust screen or no add-on): the check is blind')
    test_mode = 'TEST MODE' in log
    ok = not marker.exists() and not events.exists() and not test_mode
    return ok, (f'control inside the root: marker written; outside: add-on loaded, {len(status)} status lines, last {status[-1]!r}; '
                f'marker written: {marker.exists()}; event log: {events.exists()}; « TEST MODE » in the debug log: {test_mode}')


def main():
    args = sys.argv[1:]
    launcher = Path(args[args.index('--launcher') + 1]) if '--launcher' in args else LAUNCHER
    only = set(args[args.index('--only') + 1].split(',')) if '--only' in args else set('abcdef')
    cut = '--cut-env' in args  # the I5 break: the control's settings carry no env block, it must end BENCH INVALID
    checks = {'a': check_a, 'b': check_b, 'c': check_c, 'd': lambda: check_d(launcher), 'e': check_e,
              'f': lambda: check_f(cut), 'fc': lambda: check_fc(cut)}
    needs_claude = only & {'a', 'e', 'f', 'fc'}
    if needs_claude and not lc.batch_preflight('e10', 'haiku'):
        return 2
    results, invalid = {}, False
    for k in sorted(only):
        try:
            results[k] = checks[k]()
        except lc.BenchInvalid as e:
            invalid = True
            results[k] = (None, f'BENCH INVALID: {e}')
        except Exception as e:  # a check that cannot run is a fail, never a pass
            results[k] = (False, f'check error: {e!r}')
        ok, detail = results[k]
        print(f'E10 ({k}) {"PASS" if ok else "INVALID" if ok is None else "FAIL"}: {detail}', flush=True)
    failed = [k for k, (ok, _) in results.items() if ok is False]
    lc.log_run('e10', None if invalid and not failed else not failed,
               f'only={",".join(sorted(only))} failed={",".join(failed) or "none"} claude={_version()}')
    print('E10 PASS' if not failed and not invalid else 'E10 FAIL' if failed else 'E10 BENCH INVALID')
    return 1 if failed else 2 if invalid else 0


def _version():
    return subprocess.run(['claude', '--version'], capture_output=True, text=True).stdout.split()[0]


if __name__ == '__main__':
    sys.exit(main())
