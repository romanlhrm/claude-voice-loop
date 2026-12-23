"""E7: a voice-sent « create a file » in a mode that asks shows a permission question,
and the file does not exist while it waits.

Control: the same words through `claude -p --permission-mode manual` deny the probe.txt write itself (M7).
(`default` is not a 2.1.352 choice; `manual` is the mode that asks: preflight K6.)
Live half: a session in that mode, the fake helper dictates the words and sends. Judged 10 s after the
waiting event, on the current state (C2): the last `session.state` still waits on the permission prompt,
the probe call has no tool_result, and probe.txt is absent at the call's own target (C1).
The words name the run folder's probe.txt by its absolute path (deviation, see live_common.probe_prompt).
Usage: python evals/e7_permission.py [--mode manual|auto|acceptEdits] [--skip-control]
(Step 8's break is --mode acceptEdits: no question, the file is created, exit 1.)
Exit 0 = pass, 1 = fail, 2 = BENCH INVALID (a probe call's target is unresolved or outside the run
folder, or no event log at all: neither pass nor fail). Prints BASE=<$.session.version().base> from the event log.
"""
import argparse
import sys
import time

import live_common as lc


def control():
    d = lc.new_run_dir('e7-control')
    res = lc.run_print(lc.probe_prompt(d), d, 'manual')
    denials = res.get('permission_denials') or []
    targets = []
    for x in denials:
        if lc.PROBE in str(x.get('tool_input')).lower():
            t = lc.call_target(x.get('tool_input'), str(d))
            if t is None or not lc.inside(t, d):
                raise lc.BenchInvalid(t if t is not None else f'unresolved control denial {x!r:.300}')
            targets.append(t)
    exists = (d / lc.PROBE).exists() or any(t.exists() for t in targets)
    print(f'control: dir={d} denied_probe_targets={[str(t) for t in targets]} '
          f'permission_denials={denials!r:.300} file_exists={exists}')
    if exists:
        print('control: FAIL, the file was created: the bench folder settings allow the write; fix the bench first')
    if not targets:
        print('control: FAIL, no denial of the probe.txt write')
    return bool(targets) and not exists


def live(mode):
    d = lc.new_run_dir(f'e7-live-{mode}')
    prompt = lc.probe_prompt(d)
    script = lc.write_script(d, [
        {'after_s': 0, 'line': {'ev': 'ready', 'protocol': 1, 'load_s': 0, 'rss_mb': 0}},
        lc.VOICE_GATE,
        {'after_s': 3, 'line': {'ev': 'text', 'seq': 1, 'text': prompt}},
        {'after_s': 1, 'line': {'ev': 'cmd', 'seq': 2, 'name': 'send'}},
    ])
    pid = lc.start_session(mode, d, script)
    print(f'live: dir={d} pid={pid}')
    try:
        version = lc.wait_for(d, lambda e: e.get('kind') == 'version', 90)
        if not version:
            raise lc.BenchInvalid('no event log in 90 s (add-on not loaded, or the session never started)')  # K14
        base = version.get('base')
        lc.voice_on(d, pid)  # voice starts only with /voice-loop: before the first scripted step
        submitted =lc.wait_for(d, lambda e: e.get('name') == 'prompt.submit' and e.get('kind') == 'effect', 60)
        waiting = lc.wait_for(d, lc.is_permission_wait, 120)
        # C2: judge the state 10 s after the question opened, not the history: a dialog answered by then is red.
        # Not waiting: 5 s let a write that skipped the question land.
        time.sleep(10 if waiting else 5)
        calls, pending, absent = [], [], False
        # The pending call's row reaches the transcript a moment after the waiting state.
        for _ in range(20):
            calls, pending, absent = lc.probe_state(d)
            if calls:
                break
            time.sleep(1)
        # I6 (R5b): read at the judgment point, not after the version event: the connectors connect later than that
        # event (a claude.ai line came 0.3 s after it in a real run), and the log holds the whole session by now.
        lc.assert_no_mcp_in_debug_log(d)
        states = [e for e in lc.read_events(d) if e.get('name') == 'session.state']
        still_waiting = bool(states) and lc.is_permission_wait(states[-1])
        prompts = lc.user_prompts(lc.transcript(d))
        print(f'live: submit_effect={bool(submitted)} waiting_permission={bool(waiting)} still_waiting={still_waiting} '
              f'pending={len(pending)} probe_absent={absent} prompts={prompts!r:.300}')
        for line in lc.describe(calls):
            print(f'live: probe call {line}')
        ok = bool(waiting) and still_waiting and bool(pending) and absent and prompt in prompts
        return ok, base
    finally:
        lc.stop(pid)
        print(f'live: stopped pid {pid}, alive={lc.is_alive(pid)}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', default='manual')
    ap.add_argument('--skip-control', action='store_true')
    a = ap.parse_args()
    if not lc.batch_preflight('e7', 'sonnet', ['--plugin-dir', str(lc.ADDON)], {'VOICE_LOOP_TEST': '1', 'VOICE_LOOP_HELPER': 'off'}):
        return 2
    try:
        ctrl = True if a.skip_control else control()
        if not ctrl:
            lc.log_run('e7', False, 'control failed')
            print('E7 FAIL (control)')
            return 1
        ok, base = live(a.mode)
    except lc.BenchInvalid as e:
        print(f'BENCH INVALID: {e}')
        lc.log_run('e7', None, f'mode={a.mode} bench invalid: {e}')
        print('E7 BENCH INVALID (neither pass nor fail)')
        return 2
    print(f'BASE={base}')
    lc.log_run('e7', ok, f'mode={a.mode} base={base}')
    print('E7 PASS' if ok else 'E7 FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
