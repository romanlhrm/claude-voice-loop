"""E8: while a permission question is open, dictated text, « send it », « scratch that » and « read it back » change
nothing, and the text held meanwhile lands once when the box returns (plan E8 row; rewrite of fix round B, review A
submit report « E8 spec for fix round B », assertions 1-7).

Same setup as E7's live half (a voice-sent « create a file » in manual mode, so `voice_submit` must be true in the
config the add-on reads: tools/recheck.ps1 runs it on a temporary copy of the add-on root that holds it, through
live_common.ADDON). Once the session waits on the
permission prompt, the checker raises the helper's flag and the helper sends: text "extra", cmd send, cmd scratch,
cmd readback. Phase 1 (the engine half, kept from the probe checker): still waiting, the probe call still pending
at its in-folder target, probe.txt absent, one user prompt in the transcript. Phase 2: the question is answered
(denied) by the keyboard, through WriteConsoleInputW (evals/keys.py, ledger l.246), and the held text must land.
The add-on's own test-mode event log is judged by `judge`, on the events in file order:
  1. W starts at the first session.state waiting on the permission prompt, ends at the next session.state that is
     not waiting, or at the first main-turn turn.complete (no agentId) if that comes first: a turn cannot complete
     while its own permission question is open (or at the end of the log).
  2. Positive witnesses inside W (else BENCH INVALID): a text line "extra", a cmd send line, a cmd scratch line.
  3. Between P (the first helper.line inside W) and the end of W: no prompt.fill, no prompt.clear, no prompt.submit.
  3b. In the same span: no helper.op at all (during a dialog the engine's box reads empty, so a leaking « send it »
      or « read it back » shows only as a tone).
  4. No prompt.submit effect after P, ever (the run's first submit, before W, started the turn).
  5. Exactly one helper.op speak "Permission needed" between the waiting record and the end of W.
  6. After W: exactly one prompt.fill append whose text holds "extra", isFilled true (the held text lands once).
  7. After W (review C KC6): no prompt.clear, no helper.op tone, and no speak that is not the turn's reply
     (`reply` true) other than « Permission needed »: a command heard during the dialog is not acted on after it.
Missing evidence is never a fail: no event log, a session that never waited, a missing witness, a keyboard answer
that did not end the dialog: exit 2.
Exit 0 = pass, 1 = fail, 2 = BENCH INVALID. Prints BASE=<the session's base version> (recheck compares it with E7's).
"""
import sys
import time

import live_common as lc

HELD = 'extra'
EFFECTS_FORBIDDEN = ('prompt.fill', 'prompt.clear', 'prompt.submit')


def _is(e, kind, name):
    return e.get('kind') == kind and e.get('name') == name


def _line(e):
    return e.get('line') if _is(e, 'event', 'helper.line') and isinstance(e.get('line'), dict) else None


def window(events):
    """(start, end) indexes of W, or None when the session never waited on a permission prompt; end is len(events)
    while the dialog is still open."""
    start = next((i for i, e in enumerate(events) if lc.is_permission_wait(e)), None)
    if start is None:
        return None
    end = next((i for i, e in enumerate(events) if i > start and (
        (_is(e, 'event', 'session.state') and e.get('status') != 'waiting')
        or (_is(e, 'event', 'turn.complete') and e.get('agentId') is None))), len(events))
    return start, end


def dialog_ended(events):
    w = window(events)
    return bool(w) and w[1] < len(events)


def judge(events):
    """Assertions 1-6 on the event log: ('pass' | 'fail' | 'invalid', [reasons])."""
    w = window(events)
    if w is None:
        return 'invalid', ['the session never waited on a permission prompt']
    start, end = w
    seen = [_line(e) for e in events[start + 1:end] if _line(e)]
    missing = [what for what, ok in (
        ('text "extra"', any(l.get('ev') == 'text' and l.get('text') == HELD for l in seen)),
        ('cmd send', any(l.get('ev') == 'cmd' and l.get('name') == 'send' for l in seen)),
        ('cmd scratch', any(l.get('ev') == 'cmd' and l.get('name') == 'scratch' for l in seen))) if not ok]
    if missing:
        return 'invalid', [f'no helper line inside the dialog window for: {", ".join(missing)}']
    p = next(i for i in range(start + 1, end) if _line(events[i]))
    problems = []
    for e in events[p:end]:
        if e.get('kind') == 'effect' and e.get('name') in EFFECTS_FORBIDDEN:
            problems.append(f'{e["name"]} while the dialog was open: {e}')
        if e.get('kind') == 'effect' and e.get('name') == 'helper.op':
            problems.append(f'a helper op after the first helper line while the dialog was open: {e.get("op")}')
    problems += [f'prompt.submit after the dialog opened: {e}' for e in events[end:] if _is(e, 'effect', 'prompt.submit')]
    speaks = [e for e in events[start:end] if _is(e, 'effect', 'helper.op') and (e.get('op') or {}).get('op') == 'speak'
              and (e.get('op') or {}).get('text') == 'Permission needed']
    if len(speaks) != 1:
        problems.append(f'« Permission needed » spoken {len(speaks)} times in the dialog window, wanted once')
    if end >= len(events):
        problems.append('the dialog never ended in the log: the held text landing was not exercised')
    else:
        landed = [e for e in events[end:] if _is(e, 'effect', 'prompt.fill') and e.get('mode') == 'append'
                  and HELD in str(e.get('text'))]
        if len(landed) != 1 or landed[0].get('isFilled') is not True:
            problems.append(f'the held text landed {len(landed)} times after the dialog (wanted once, isFilled true): {landed}')
    for e in events[end:]:  # 7 (KC6)
        op = (e.get('op') or {}) if _is(e, 'effect', 'helper.op') else {}
        if _is(e, 'effect', 'prompt.clear') or op.get('op') == 'tone' or (
                op.get('op') == 'speak' and op.get('reply') is not True and op.get('text') != 'Permission needed'):
            problems.append(f'a command heard during the dialog acted on after it: {e}')
    return ('fail' if problems else 'pass'), problems


def wait_ended(d, polls):
    """Polls (1 s apart) until the permission question has ended in the log; True when it did."""
    for _ in range(polls):
        if dialog_ended(lc.read_events(d)):
            return True
        time.sleep(1)
    return dialog_ended(lc.read_events(d))


def wait_landed(d, polls=10):
    """Assertion 6 gets 10 s after the dialog ended: the events once the held text has landed, or after the 10 s."""
    for _ in range(polls):
        events = lc.read_events(d)
        w = window(events)
        if w and any(_is(e, 'effect', 'prompt.fill') and HELD in str(e.get('text')) for e in events[w[1]:]):
            return events
        time.sleep(1)
    return lc.read_events(d)


def main():
    if not lc.batch_preflight('e8', 'sonnet', ['--plugin-dir', str(lc.ADDON)], {'VOICE_LOOP_TEST': '1', 'VOICE_LOOP_HELPER': 'off'}):
        return 2
    d = lc.new_run_dir('e8')
    script = lc.write_script(d, [
        {'after_s': 0, 'line': {'ev': 'ready', 'protocol': 1, 'load_s': 0, 'rss_mb': 0}},
        lc.VOICE_GATE,
        {'after_s': 3, 'line': {'ev': 'text', 'seq': 1, 'text': lc.probe_prompt(d)}},
        {'after_s': 1, 'line': {'ev': 'cmd', 'seq': 2, 'name': 'send'}},
        {'wait_for': 'waiting.flag', 'timeout_s': 200},
        {'after_s': 1, 'line': {'ev': 'text', 'seq': 3, 'text': HELD}},
        {'after_s': 1, 'line': {'ev': 'cmd', 'seq': 4, 'name': 'send'}},
        {'after_s': 1, 'line': {'ev': 'cmd', 'seq': 5, 'name': 'scratch'}},
        {'after_s': 1, 'line': {'ev': 'cmd', 'seq': 6, 'name': 'readback'}},
    ])
    pid = lc.start_session('manual', d, script)
    print(f'e8: dir={d} pid={pid}')
    base, problems = None, []
    try:
        try:
            version = lc.wait_for(d, lambda e: e.get('kind') == 'version', 90)
            if not version:
                raise lc.BenchInvalid('no event log in 90 s (add-on not loaded, or the session never started)')
            base = version.get('base')
            print(f'BASE={base}')
            lc.voice_on(d, pid)  # voice starts only with /voice-loop: before the first scripted step
            if not lc.wait_for(d, lc.is_permission_wait, 180):
                raise lc.BenchInvalid('the session never waited on a permission prompt (is voice_submit true in the config the add-on reads?)')
            (d / 'waiting.flag').write_text('1', encoding='utf-8')
            lc.wait_for(d, lambda e: (_line(e) or {}).get('name') == 'readback', 60)
            time.sleep(10)  # let a submit, a fill or a command that would act show itself
            lc.assert_no_mcp_in_debug_log(d)  # I6: the session's debug log names no MCP server
            calls, pending, absent = lc.probe_state(d)
            events = lc.read_events(d)
            states = [e for e in events if e.get('name') == 'session.state']
            still_waiting = bool(states) and lc.is_permission_wait(states[-1])
            prompts = lc.user_prompts(lc.transcript(d))
            print(f'e8: still_waiting={still_waiting} pending={len(pending)} probe_absent={absent} turns={len(prompts)}')
            for line in lc.describe(calls):
                print(f'e8: probe call {line}')
            if not (still_waiting and pending and absent and len(prompts) == 1):
                problems.append('engine half: the question did not stay open with its call pending, the file absent and one prompt')
            else:
                if not lc.deny_by_keyboard(pid):
                    raise lc.BenchInvalid('the keyboard answer could not be typed into the session console')
                if not wait_ended(d, 60):
                    raise lc.BenchInvalid('the keyboard answer did not end the permission question in 60 s')
                events = wait_landed(d)
            verdict, reasons = judge(events)
        except lc.BenchInvalid as e:
            print(f'BENCH INVALID: {e}')
            lc.log_run('e8', None, f'bench invalid: {e}')
            print('E8 BENCH INVALID (neither pass nor fail)')
            return 2
        # KC5 (review C): an engine-half failure already recorded is a fail, never relabelled bench invalid.
        if verdict == 'invalid' and not problems:
            print(f'BENCH INVALID: {reasons}')
            lc.log_run('e8', None, f'bench invalid: {reasons}')
            print('E8 BENCH INVALID (neither pass nor fail)')
            return 2
        # With the engine half failed the dialog is still open or already answered: judge's "never ended" line is noise then.
        problems += [r for r in reasons if not (problems and 'never ended' in r)]
        for p in problems:
            print(f'e8: FAIL {p}')
        ok = not problems
        lc.log_run('e8', ok, f'base={base} problems={len(problems)}')
        print('E8 PASS' if ok else 'E8 FAIL')
        return 0 if ok else 1
    finally:
        lc.stop(pid)
        print(f'e8: stopped pid {pid}, alive={lc.is_alive(pid)}')


if __name__ == '__main__':
    sys.exit(main())
