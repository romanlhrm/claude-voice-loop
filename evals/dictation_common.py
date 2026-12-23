"""E1, E3, E4 (review A, « checks » Must-cover 2): the checkers behind the EVALS rows that were a GAP.

`judge_e1`, `judge_e3`, `judge_e4` are pure: they read the add-on's test-mode event log (register.ts:267-298 shapes:
`prompt.fill {mode, id, text, isFilled}`, `prompt.clear {purpose, id, text, isFilled}`, `prompt.submit {id, text}`,
`prompt.submit.result {id, ok}`, `helper.op {op}`, `helper.line {line}`) and, where the row says so, the session
transcript's user prompts. Each returns ('pass' | 'fail' | 'invalid', reasons). `invalid` is missing evidence (a heard
line that never reached the add-on, no read-back line): infrastructure, exit 2, never a fail.
`run_session` is the live driver the three entry scripts share: a fake-helper script (no sound, no models) in a
throwaway under the bench, MCP off, judged on the event log. It plays no sound: the helper's transcription of speech
is covered by tests/integration; these checks cover the add-on half (what lands in the box, what is sent, and when).
Live runs are the controller's, after the merge. E3 and E4 need `voice_submit` true in the config the add-on reads
(tools/recheck.ps1 shows the pattern: a temporary copy of the add-on root that holds it, passed as
VOICE_LOOP_PLUGIN_DIR; the repo's own config is never written true).
"""
import re
import time

import live_common as lc

NOTE = 'The helper is a fake that plays the script; the real helper on test audio (the plan row) is the controller\'s call.'


def effects(events, name, **where):
    return [e for e in events if e.get('kind') == 'effect' and e.get('name') == name and all(e.get(k) == v for k, v in where.items())]


def named(events, name):
    return [e for e in events if e.get('kind') == 'event' and e.get('name') == name]


def helper_lines(events):
    return [(i, e['line']) for i, e in enumerate(events) if e.get('name') == 'helper.line' and isinstance(e.get('line'), dict)]


def ops(events, op=None, name=None):
    return [(i, e['op']) for i, e in enumerate(events) if e.get('kind') == 'effect' and e.get('name') == 'helper.op'
            and isinstance(e.get('op'), dict) and (op is None or e['op'].get('op') == op) and (name is None or e['op'].get('name') == name)]


def squash(s):
    return ' '.join(str(s).split())


def heard(events, text):
    return any(l.get('ev') == 'text' and l.get('text') == text for _, l in helper_lines(events))


def judge_e1(events, texts, prompts):
    """Three utterances, then « read it back ». `texts`: what the helper heard, in order."""
    if not all(heard(events, t) for t in texts) or not any(l.get('ev') == 'cmd' and l.get('name') == 'readback' for _, l in helper_lines(events)):
        return 'invalid', ['a scripted utterance or the read-back line never reached the add-on']
    problems = []
    fills = effects(events, 'prompt.fill')
    if [squash(f.get('text')) for f in fills] != [squash(t) for t in texts]:
        problems.append(f'the appends were {[f.get("text") for f in fills]}, wanted the heard texts in order {texts}')
    if [f for f in fills if f.get('mode') != 'append' or f.get('isFilled') is not True]:
        problems.append('an append was not an append or was refused')
    ids = [f.get('id') for f in fills]
    if any(not isinstance(i, int) for i in ids) or ids != sorted(set(ids)):
        problems.append(f'the append ids do not strictly increase: {ids}')
    if fills and fills[0].get('text') != fills[0].get('text', '').lstrip():
        problems.append('the first append starts with a separator, but the box was empty')
    for name in ('prompt.clear', 'prompt.submit'):
        if effects(events, name):
            problems.append(f'{name} in a run that only dictates')
    if prompts:
        problems.append(f'a turn started: {prompts!r}')
    after = [o for i, o in ops(events, 'speak') if i > max(i for i, l in helper_lines(events) if l.get('name') == 'readback')]
    if len(after) != 1 or squash(after[0].get('text')) != squash(' '.join(texts)):
        problems.append(f'the read-back said {[o.get("text") for o in after]}, wanted the three texts once each, in order')
    return ('fail' if problems else 'pass'), problems


def judge_e3(events, sent, prompts):
    """`sent`: the utterances, each followed by « send it » in the script; then one « send it » on an empty box."""
    sends = [i for i, l in helper_lines(events) if l.get('ev') == 'cmd' and l.get('name') == 'send']
    if len(sends) != len(sent) + 1 or not all(heard(events, t) for t in sent):
        return 'invalid', [f'{len(sends)} send lines reached the add-on, wanted {len(sent) + 1}, or an utterance was lost']
    problems = []
    clears = effects(events, 'prompt.clear', purpose='send')
    submits = effects(events, 'prompt.submit')
    results = named(events, 'prompt.submit.result')
    if len(submits) != len(sent) or len(clears) != len(sent):
        problems.append(f'{len(clears)} send clears and {len(submits)} submits, wanted {len(sent)} each (no submit without a « send it » on a box)')
    for k, text in enumerate(sent):
        if k >= len(clears) or k >= len(submits):
            break
        c, s = clears[k], submits[k]
        if c.get('isFilled') is not True:
            problems.append(f'send {k + 1}: the clear was refused')
        if squash(c.get('text')) != squash(text):
            problems.append(f'send {k + 1}: the box held {c.get("text")!r}, the utterance was {text!r}')
        if str(s.get('text')).rstrip() != str(c.get('text')).rstrip():
            problems.append(f'send {k + 1}: the submit {s.get("text")!r} is not the clear\'s text {c.get("text")!r}')
        if events.index(s) < events.index(c):
            problems.append(f'send {k + 1}: the submit came before the clear')
        if k < len(prompts) and squash(prompts[k]) != squash(text):
            problems.append(f'send {k + 1}: the transcript prompt is {prompts[k]!r}, not the box text {text!r}')
        if sum(1 for r in results if r.get('id') == s.get('id') and r.get('ok') is True) != 1:
            problems.append(f'send {k + 1}: not exactly one ok submit result')
    if len(prompts) != len(sent):
        problems.append(f'{len(prompts)} prompts in the transcript, wanted {len(sent)}')
    for k in range(1, len(prompts)):
        if squash(sent[0]) in squash(prompts[k]):
            problems.append(f'prompt {k + 1} holds the text of the first')
    last = sends[-1]
    if not [o for i, o in ops(events, 'tone', 'nothing') if i > last]:
        problems.append('« send it » on an empty box gave no « nothing » tone')
    if [e for e in events[last:] if e.get('kind') == 'effect' and e.get('name') in ('prompt.clear', 'prompt.submit')]:
        problems.append('« send it » on an empty box cleared or submitted')
    return ('fail' if problems else 'pass'), problems


def judge_e4(events, wrong, right, prompts):
    """Dictate `wrong`, « scratch that », dictate `right`, « send it »."""
    if not (heard(events, wrong) and heard(events, right)) or not any(l.get('name') in ('scratch', 'send') for _, l in helper_lines(events)):
        return 'invalid', ['a scripted utterance or command never reached the add-on']
    problems = []
    scratch = effects(events, 'prompt.clear', purpose='scratch')
    if len(scratch) != 1 or scratch[0].get('isFilled') is not True or squash(wrong) not in squash(scratch[0].get('text')):
        problems.append(f'the scratch clear was {[(c.get("text"), c.get("isFilled")) for c in scratch]}, wanted one that held {wrong!r}')
    if not ops(events, 'tone', 'cleared'):
        problems.append('no « cleared » tone')
    submits = effects(events, 'prompt.submit')
    if len(submits) != 1:
        problems.append(f'{len(submits)} submits, wanted one')
    else:
        words = {w.lower() for w in re.findall(r"[^\W_]{4,}", wrong)} - {w.lower() for w in re.findall(r"[^\W_]{4,}", right)}
        for where, text in (('submit', submits[0].get('text')), *(('prompt', p) for p in prompts)):
            if squash(right) not in squash(text):
                problems.append(f'the {where} {text!r} lacks {right!r}')
            if words & {w.lower() for w in re.findall(r"[^\W_]+", str(text))}:
                problems.append(f'the {where} {text!r} holds words of the scratched text')
    if len(prompts) != 1:
        problems.append(f'{len(prompts)} prompts in the transcript, wanted one')
    return ('fail' if problems else 'pass'), problems


def run_session(name, entries, drive, judge, summary):
    """The shared live driver. `drive(d)` plays the run after the session started (writes stage flags, waits);
    `judge(events, prompts)` returns the verdict; exit 0 pass / 1 fail / 2 bench invalid."""
    if not lc.batch_preflight(name, 'sonnet', ['--plugin-dir', str(lc.ADDON)], {'VOICE_LOOP_TEST': '1', 'VOICE_LOOP_HELPER': 'off'}):
        return 2
    d = lc.new_run_dir(name)
    pid = lc.start_session('manual', d, lc.write_script(d, entries))
    print(f'{name}: dir={d} pid={pid}. {NOTE}')
    try:
        try:
            version = lc.wait_for(d, lambda e: e.get('kind') == 'version', 90)
            if not version:
                raise lc.BenchInvalid('no event log in 90 s (add-on not loaded, or the session never started)')
            print(f'BASE={version.get("base")}')
            lc.voice_on(d, pid)  # voice starts only with /voice-loop: before the first scripted step
            drive(d)
            time.sleep(5)
            lc.assert_no_mcp_in_debug_log(d)
            status, reasons = judge(lc.read_events(d), lc.user_prompts(lc.transcript(d)))
        except lc.BenchInvalid as e:
            status, reasons = 'invalid', [str(e)]
        for r in reasons:
            print(f'{name}: {"BENCH INVALID" if status == "invalid" else "FAIL"} {r}')
        lc.log_run(name, {'pass': True, 'fail': False}.get(status), f'{summary} {status} problems={len(reasons)}')
        print({'pass': f'{name.upper()} PASS', 'fail': f'{name.upper()} FAIL', 'invalid': f'{name.upper()} BENCH INVALID (neither pass nor fail)'}[status])
        return {'pass': 0, 'fail': 1, 'invalid': 2}[status]
    finally:
        lc.stop(pid)
        print(f'{name}: stopped pid {pid}, alive={lc.is_alive(pid)}')


def voice_gate():
    return dict(lc.VOICE_GATE)


def ready():
    return {'after_s': 0, 'line': {'ev': 'ready', 'protocol': 1, 'load_s': 0, 'rss_mb': 0}}


def say(seq, text, after=2):
    return {'after_s': after, 'line': {'ev': 'text', 'seq': seq, 'text': text}}


def cmd(seq, name, after=2):
    return {'after_s': after, 'line': {'ev': 'cmd', 'seq': seq, 'name': name}}


def wait_turns(d, n, timeout=240):
    """Waits for the n-th completed turn in the event log."""
    end = time.time() + timeout
    while time.time() < end:
        if len(named(lc.read_events(d), 'turn.complete')) >= n:
            return
        time.sleep(1)
    raise lc.BenchInvalid(f'turn {n} did not complete in {timeout} s')
