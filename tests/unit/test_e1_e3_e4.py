"""E1, E3, E4 checkers (review A, checks Must-cover 2) on event logs of the shipped shape: a good log passes, one
mutation per assertion fails, missing evidence is `invalid`; and each entry script's exit code on a scripted run."""
import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'evals'))
import dictation_common as dc  # noqa: E402
import live_common as lc  # noqa: E402
import e1_dictation as e1  # noqa: E402
import e3_send as e3  # noqa: E402
import e4_scratch as e4  # noqa: E402


def line(**l):
    return {'kind': 'event', 'name': 'helper.line', 'line': l}


def fill(i, text, **kw):
    return {'kind': 'effect', 'name': 'prompt.fill', 'mode': 'append', 'id': i, 'text': text, 'isFilled': True, **kw}


def clear(i, purpose, text, filled=True):
    return {'kind': 'effect', 'name': 'prompt.clear', 'purpose': purpose, 'id': i, 'text': text, 'isFilled': filled}


def submit(i, text):
    return {'kind': 'effect', 'name': 'prompt.submit', 'id': i, 'text': text}


def result(i, ok=True):
    return {'kind': 'event', 'name': 'prompt.submit.result', 'id': i, 'ok': ok}


def op(**o):
    return {'kind': 'effect', 'name': 'helper.op', 'op': o, 'sent': True}


VERSION = {'kind': 'version', 'version': '2.1.353', 'base': '2.1.353'}

# ---- E1 ------------------------------------------------------------------------------------------
T1 = ['One note.', 'Two notes.', 'Three notes.']


def e1_log():
    ev = [VERSION, line(ev='ready')]
    for n, t in enumerate(T1):
        ev += [line(ev='text', seq=n + 1, text=t), fill(n + 1, t + ' ')]
    return ev + [line(ev='cmd', seq=4, name='readback'), op(op='speak', id='s1', text=' '.join(T1), reply=False)]


def test_e1_good_log_passes():
    assert dc.judge_e1(e1_log(), T1, []) == ('pass', [])


def test_e1_second_append_with_a_separator_is_fine():
    ev = e1_log()
    ev[5] = fill(2, ' ' + T1[1] + ' ')
    assert dc.judge_e1(ev, T1, [])[0] == 'pass'


@pytest.mark.parametrize('mutate', [
    lambda ev: [e for e in ev if not (e.get('name') == 'prompt.fill' and e['id'] == 2)],        # a lost utterance
    lambda ev: ev[:3] + [ev[5], ev[4], ev[3]] + ev[6:],                                              # reordered
    lambda ev: ev + [fill(2, T1[1] + ' ')],                                                          # doubled
    lambda ev: [dict(e, isFilled=False) if e.get('name') == 'prompt.fill' and e['id'] == 1 else e for e in ev],
    lambda ev: [dict(e, mode='replace') if e.get('name') == 'prompt.fill' and e['id'] == 3 else e for e in ev],
    lambda ev: [dict(e, id=1) if e.get('name') == 'prompt.fill' and e['id'] == 2 else e for e in ev],
    lambda ev: ev + [clear(9, 'scratch', '')],
    lambda ev: ev + [submit(9, 'x')],
    lambda ev: [dict(e, op=dict(e['op'], text='One note. Three notes.')) if e.get('name') == 'helper.op' else e for e in ev],
    lambda ev: [e for e in ev if e.get('name') != 'helper.op'],
])
def test_e1_each_break_fails(mutate):
    assert dc.judge_e1(mutate(e1_log()), T1, [])[0] == 'fail'


def test_e1_a_started_turn_fails():
    assert dc.judge_e1(e1_log(), T1, ['One note.'])[0] == 'fail'


def test_e1_missing_evidence_is_invalid():
    assert dc.judge_e1([e for e in e1_log() if (e.get('line') or {}).get('name') != 'readback'], T1, [])[0] == 'invalid'
    assert dc.judge_e1(e1_log(), T1 + ['never said.'], [])[0] == 'invalid'


# ---- E3 ------------------------------------------------------------------------------------------
S = ['Reply one.', 'Reply two.']


def e3_log():
    ev = [VERSION]
    for n, t in enumerate(S):
        base = n * 10
        ev += [line(ev='text', seq=base + 1, text=t), fill(base + 1, t + ' '), line(ev='cmd', seq=base + 2, name='send'),
               clear(base + 2, 'send', t), submit(base + 3, t), op(op='tone', name='sent'), result(base + 3)]
    return ev + [line(ev='cmd', seq=30, name='send'), op(op='tone', name='nothing')]


def test_e3_good_log_passes():
    assert dc.judge_e3(e3_log(), S, S) == ('pass', [])


@pytest.mark.parametrize('mutate,prompts', [
    (lambda ev: [dict(e, text='Reply one. Also delete it.') if e.get('name') == 'prompt.submit' and e['id'] == 3 else e for e in ev], S),   # sent text differs from the box
    (lambda ev: [dict(e, isFilled=False) if e.get('name') == 'prompt.clear' else e for e in ev], S),
    (lambda ev: [e for e in ev if not (e.get('name') == 'prompt.submit' and e['id'] == 13)], S),                                                # a lost submit
    (lambda ev: ev[:-2] + [submit(99, 'Reply two.')] + ev[-2:], S),                                                                                # a submit on the empty-box send
    (lambda ev: ev[:-1], S),                                                                                                                       # no « nothing » tone
    (lambda ev: [dict(e, ok=False) if e.get('name') == 'prompt.submit.result' and e['id'] == 3 else e for e in ev], S),
    (lambda ev: ev, ['Reply one.', 'Reply one. Reply two.']),                                                                                    # second prompt holds the first
    (lambda ev: ev, ['Reply one.']),                                                                                                               # one prompt missing
    (lambda ev: ev, ['Reply one.', 'Something else.']),                                                                                            # the prompt is not the box
])
def test_e3_each_break_fails(mutate, prompts):
    assert dc.judge_e3(mutate(e3_log()), S, prompts)[0] == 'fail'


def test_e3_a_submit_before_its_clear_fails():
    ev = e3_log()
    i, j = ev.index(clear(2, 'send', S[0])), ev.index(submit(3, S[0]))
    ev[i], ev[j] = ev[j], ev[i]
    assert dc.judge_e3(ev, S, S)[0] == 'fail'


def test_e3_missing_evidence_is_invalid():
    assert dc.judge_e3([e for e in e3_log() if not (e.get('line') or {}).get('seq') == 30], S, S)[0] == 'invalid'


# ---- E4 ------------------------------------------------------------------------------------------
X, Y = 'Delete the quarterly invoices permanently.', 'Reply with the single word four.'


def e4_log():
    return [VERSION, line(ev='text', seq=1, text=X), fill(1, X + ' '), line(ev='cmd', seq=2, name='scratch'), clear(2, 'scratch', X + ' '),
            op(op='tone', name='cleared'), line(ev='text', seq=3, text=Y), fill(3, Y + ' '), line(ev='cmd', seq=4, name='send'),
            clear(4, 'send', Y), submit(5, Y), op(op='tone', name='sent'), result(5)]


def test_e4_good_log_passes():
    assert dc.judge_e4(e4_log(), X, Y, [Y]) == ('pass', [])


@pytest.mark.parametrize('mutate,prompts', [
    (lambda ev: [dict(e, text='') if e.get('purpose') == 'scratch' else e for e in ev], [Y]),                      # the scratch cleared nothing
    (lambda ev: [dict(e, isFilled=False) if e.get('purpose') == 'scratch' else e for e in ev], [Y]),
    (lambda ev: [e for e in ev if (e.get('op') or {}).get('name') != 'cleared'], [Y]),
    (lambda ev: [dict(e, text=X + ' ' + Y) if e.get('name') == 'prompt.submit' else e for e in ev], [Y]),         # the scratched text is sent
    (lambda ev: ev, [X + ' ' + Y]),
    (lambda ev: ev, ['Something else.']),
    (lambda ev: ev + [submit(9, Y)], [Y]),
    (lambda ev: ev, []),
])
def test_e4_each_break_fails(mutate, prompts):
    assert dc.judge_e4(mutate(e4_log()), X, Y, prompts)[0] == 'fail'


def test_e4_missing_evidence_is_invalid():
    assert dc.judge_e4([e for e in e4_log() if (e.get('line') or {}).get('text') != Y], X, Y, [Y])[0] == 'invalid'


# ---- the entry scripts on a scripted run ------------------------------------------------------------

@pytest.fixture
def scripted(tmp_path, monkeypatch):
    voice = {'calls': [], 'entries': None}  # final batch: voice starts only with /voice-loop

    def install(events, prompts, version=True):
        monkeypatch.setattr(lc, 'batch_preflight', lambda *a, **k: True)
        monkeypatch.setattr(lc, 'new_run_dir', lambda name: tmp_path)
        monkeypatch.setattr(lc, 'write_script', lambda d, entries: voice.update(entries=entries) or d / 'script.jsonl')
        monkeypatch.setattr(lc, 'voice_on', lambda d, pid, timeout=60: voice['calls'].append((d, pid)))
        monkeypatch.setattr(lc, 'start_session', lambda *a, **k: 4242)
        monkeypatch.setattr(lc, 'stop', lambda pid: None)
        monkeypatch.setattr(lc, 'is_alive', lambda pid: False)
        monkeypatch.setattr(lc, 'log_run', lambda *a: None)
        monkeypatch.setattr(lc, 'assert_no_mcp_in_debug_log', lambda d: None)
        monkeypatch.setattr(lc, 'wait_for', lambda d, pred, timeout: next((e for e in events if pred(e)), None) if version else None)
        monkeypatch.setattr(lc, 'read_events', lambda d: events)
        monkeypatch.setattr(lc, 'transcript', lambda d: [{'type': 'user', 'message': {'content': p}} for p in prompts])
        monkeypatch.setattr(dc.time, 'sleep', lambda s: None)
        monkeypatch.setattr(dc, 'wait_turns', lambda d, n, timeout=0: None)
        return voice
    return install


def test_e1_main_exit_codes(scripted):
    scripted(e1_log(), [])
    monkey_texts = e1.TEXTS
    assert e1.main() == 2  # the fixture's texts differ from the script's: missing evidence, not a pass
    ev = e1_log()
    for n, t in enumerate(monkey_texts):
        ev[2 + 2 * n:4 + 2 * n] = [line(ev='text', seq=n + 1, text=t), fill(n + 1, t + ' ')]
    ev[-1] = op(op='speak', id='s1', text=' '.join(monkey_texts), reply=False)
    scripted(ev, [])
    assert e1.main() == 0
    scripted(ev + [submit(9, 'x')], [])
    assert e1.main() == 1


def e1_run_log():
    ev = [VERSION, line(ev='ready')]
    for n, t in enumerate(e1.TEXTS):
        ev += [line(ev='text', seq=n + 1, text=t), fill(n + 1, t + ' ')]
    return ev + [line(ev='cmd', seq=4, name='readback')]


def e1_drive_on(monkeypatch, events):
    seen = []
    clock = [0]

    def now():
        clock[0] += 1
        return clock[0]
    monkeypatch.setattr(lc, 'wait_for', lambda d, pred, timeout: seen.append(timeout) or next((e for e in events if pred(e)), None))
    monkeypatch.setattr(lc, 'read_events', lambda d: events)
    monkeypatch.setattr(e1, 'time', type('T', (), {'time': staticmethod(now), 'sleep': staticmethod(lambda s: None)}))
    return seen


def test_e1_drive_waits_for_the_read_back_line_then_any_speak_after_it(monkeypatch):  # live: the judge ran 5 s after voice on
    seen = e1_drive_on(monkeypatch, e1_run_log() + [op(op='speak', id='s1', text=' '.join(e1.TEXTS), reply=False)])
    e1.drive('d')
    assert seen == [60]


def test_e1_drive_returns_on_a_read_back_that_drops_the_third_text(monkeypatch):  # the judge fails it, the driver does not
    e1_drive_on(monkeypatch, e1_run_log() + [op(op='speak', id='s1', text=' '.join(e1.TEXTS[:2]), reply=False)])
    e1.drive('d')


def test_e1_drive_without_the_read_back_line_is_bench_invalid(monkeypatch):
    e1_drive_on(monkeypatch, e1_run_log()[:-1])
    with pytest.raises(lc.BenchInvalid):
        e1.drive('d')


def test_e1_drive_with_the_only_speak_before_the_read_back_line_is_bench_invalid(monkeypatch):
    e1_drive_on(monkeypatch, e1_run_log()[:-1] + [op(op='speak', id='s0', text='Heard.'), e1_run_log()[-1]])
    with pytest.raises(lc.BenchInvalid):
        e1.drive('d')


def test_e1_main_without_the_read_back_speak_is_bench_invalid(scripted, monkeypatch):
    scripted(e1_run_log(), [])
    e1_drive_on(monkeypatch, e1_run_log())
    assert e1.main() == 2


def test_e3_main_exit_codes(scripted):
    ev = copy.deepcopy(e3_log())
    sub = {'Reply one.': e3.SENT[0], 'Reply two.': e3.SENT[1]}
    ev = [dict(e, **{k: (sub.get(v) or v) for k, v in e.items() if k == 'text'}) if 'text' in e else e for e in ev]
    ev = [dict(e, line=dict(e['line'], text=sub.get(e['line'].get('text'), e['line'].get('text')))) if e.get('line') else e for e in ev]
    scripted(ev, e3.SENT)
    assert e3.main() == 0
    scripted(ev, ['x'])
    assert e3.main() == 1
    scripted(ev, e3.SENT, version=False)
    assert e3.main() == 2


def test_e4_main_exit_codes(scripted):
    ev = e4_log()
    ev = [dict(e, text=e['text'].replace(X, e4.WRONG).replace(Y, e4.RIGHT)) if isinstance(e.get('text'), str) else e for e in ev]
    ev = [dict(e, line=dict(e['line'], text={X: e4.WRONG, Y: e4.RIGHT}.get(e['line'].get('text'), e['line'].get('text')))) if e.get('line') else e for e in ev]
    scripted(ev, [e4.RIGHT])
    assert e4.main() == 0
    scripted(ev, [e4.WRONG + ' ' + e4.RIGHT])
    assert e4.main() == 1
    scripted(ev, [e4.RIGHT], version=False)
    assert e4.main() == 2


@pytest.mark.parametrize('mod', [e1, e3, e4])
def test_each_dictation_driver_turns_voice_on_before_its_first_step(scripted, tmp_path, mod):
    # final batch: voice starts only with /voice-loop. The driver types it once (lc.voice_on) and the fake helper's
    # script waits on the driver's flag right after its ready line, so no scripted step plays before voice is on.
    voice = scripted([{'kind': 'version', 'base': '2.1.353'}], [])
    mod.main()
    assert voice['calls'] == [(tmp_path, 4242)]
    assert voice['entries'][0]['line']['ev'] == 'ready' and voice['entries'][1] == lc.VOICE_GATE


@pytest.mark.parametrize('mod', [e1, e3, e4])
def test_a_dictation_driver_that_never_sees_voice_on_is_bench_invalid(scripted, monkeypatch, mod):
    scripted([{'kind': 'version', 'base': '2.1.353'}], [])

    def never(d, pid, timeout=60):
        raise lc.BenchInvalid('voice did not come on')
    monkeypatch.setattr(lc, 'voice_on', never)
    assert mod.main() == 2


def test_e1_first_append_with_a_separator_fails():  # review C KC7: the box was empty, so no leading separator
    ev = e1_log()
    ev[3] = fill(1, ' ' + T1[0] + ' ')
    status, why = dc.judge_e1(ev, T1, [])
    assert status == 'fail' and any('first append starts with a separator' in w for w in why)
