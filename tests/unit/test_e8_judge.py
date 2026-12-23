"""E8 (rewrite, fix round B): `judge` on the reviewer's shipped-add-on log (must pass) and on the leak mutant M12 (must
fail), one case per assertion, and main() on scripted sessions for the missing-evidence exits (review A: submit
report « E8 spec for fix round B », K14, K17)."""
import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'evals'))
sys.path.insert(0, str(Path(__file__).parent))
import live_common as lc  # noqa: E402
import e8_dialog as e8  # noqa: E402
from test_bench_evals import FakeSession, bench  # noqa: E402,F401  (bench is a fixture)

LOGS = Path(__file__).parent / 'e8_logs'


def load(name):
    return [json.loads(l) for l in (LOGS / f'{name}.jsonl').read_text(encoding='utf-8').splitlines()]


def at(events, **line):
    """Index of the first helper.line whose line holds all the given fields."""
    return next(i for i, e in enumerate(events) if e.get('name') == 'helper.line' and all(e['line'].get(k) == v for k, v in line.items()))


# ---- the two real logs --------------------------------------------------------------------------

def test_the_shipped_addon_log_passes():
    assert e8.judge(load('shipped')) == ('pass', [])


def test_the_leak_mutant_m12_fails_on_3_and_3b():
    status, why = e8.judge(load('leak_m12'))
    assert status == 'fail'
    assert any('prompt.clear' in w for w in why)            # assertion 3: the scratch clear
    assert sum('helper op' in w for w in why) == 3          # assertion 3b: tone nothing, cleared, nothing
    assert any('never ended' not in w and 'landed 0' in w for w in why)  # assertion 6: nothing held landed


# ---- one case per assertion ---------------------------------------------------------------------

def inject(events, extra, **line):
    out = copy.deepcopy(events)
    out.insert(at(out, **line) + 1, extra)
    return out


def test_a_fill_while_the_dialog_is_open_fails():  # 3
    e = inject(load('shipped'), {'kind': 'effect', 'name': 'prompt.fill', 'mode': 'append', 'text': 'x', 'isFilled': True}, ev='text', seq=3)
    assert e8.judge(e)[0] == 'fail'


def test_a_clear_while_the_dialog_is_open_fails():  # 3
    e = inject(load('shipped'), {'kind': 'effect', 'name': 'prompt.clear', 'purpose': 'scratch', 'text': '', 'isFilled': True}, ev='cmd', name='scratch')
    assert e8.judge(e)[0] == 'fail'


def test_a_helper_op_alone_while_the_dialog_is_open_fails():  # 3b, a read-back or send leak shows only as a tone
    e = inject(load('shipped'), {'kind': 'effect', 'name': 'helper.op', 'op': {'op': 'tone', 'name': 'nothing'}, 'sent': True}, ev='cmd', name='readback')
    assert e8.judge(e)[0] == 'fail'


def test_a_submit_while_the_dialog_is_open_fails():  # 3 and 4
    e = inject(load('shipped'), {'kind': 'effect', 'name': 'prompt.submit', 'id': 9, 'text': 'extra'}, ev='cmd', name='send', seq=4)
    assert e8.judge(e)[0] == 'fail'


def test_a_submit_after_the_dialog_ended_fails():  # 4
    e = load('shipped') + [{'kind': 'effect', 'name': 'prompt.submit', 'id': 9, 'text': 'extra'}]
    assert e8.judge(e)[0] == 'fail'


def test_the_first_submit_before_the_dialog_is_not_a_failure():  # 4: the run's own submit started the turn
    assert any(x.get('name') == 'prompt.submit' for x in load('shipped'))
    assert e8.judge(load('shipped'))[0] == 'pass'


def test_permission_needed_twice_fails_and_never_fails():  # 5
    e = load('shipped')
    speak = next(x for x in e if (x.get('op') or {}).get('op') == 'speak')
    assert e8.judge(e + [])[0] == 'pass'
    twice = copy.deepcopy(e)
    twice.insert(e.index(speak) + 1, copy.deepcopy(speak))
    assert e8.judge(twice)[0] == 'fail'
    never = [x for x in e if x is not speak]
    assert e8.judge(never)[0] == 'fail'


def test_the_held_text_never_landing_fails():  # 6
    e = load('shipped')[:-1]
    assert e8.judge(e)[0] == 'fail'


def test_the_held_text_landing_twice_fails():  # 6
    e = load('shipped')
    assert e8.judge(e + [e[-1]])[0] == 'fail'


def test_the_held_text_landing_not_filled_fails():  # 6
    e = load('shipped')
    e[-1] = dict(e[-1], isFilled=False)
    assert e8.judge(e)[0] == 'fail'


def test_the_held_text_landing_as_a_replace_fails():  # 6
    e = load('shipped')
    e[-1] = dict(e[-1], mode='replace')
    assert e8.judge(e)[0] == 'fail'


def test_a_dialog_that_never_ends_in_the_log_fails_6_as_not_exercised():
    e = load('shipped')
    e = e[:-2]  # drop the end-of-dialog state and the held fill
    status, why = e8.judge(e)
    assert status == 'fail' and any('never ended' in w for w in why)


@pytest.mark.parametrize('drop', [('text', None), ('cmd', 'send'), ('cmd', 'scratch')])
def test_a_missing_witness_is_bench_invalid(drop):  # 2
    ev_name, name = drop
    e = [x for x in load('shipped') if not ((x.get('line') or {}).get('ev') == ev_name and (name is None or x['line'].get('name') == name)
                                             and (x['line'].get('text') == 'extra' or name))]
    status, _ = e8.judge(e)
    assert status == 'invalid'


def test_no_waiting_record_is_bench_invalid():
    assert e8.judge([x for x in load('shipped') if x.get('status') != 'waiting'])[0] == 'invalid'


# ---- main() on a scripted session ----------------------------------------------------------------

def test_main_passes_on_the_shipped_shape(bench):
    bench(FakeSession(e8=True))
    assert e8.main() == 0


def test_main_fails_when_the_held_text_never_lands(bench):
    bench(FakeSession(e8=True, held=False))
    assert e8.main() == 1


def test_main_with_no_event_log_is_bench_invalid(bench):
    s = bench(FakeSession(e8=True))
    s.events = []
    assert e8.main() == 2


def test_main_with_a_session_that_never_waited_is_bench_invalid(bench):
    s = bench(FakeSession(e8=True))
    s.events = [x for x in s.events if x.get('status') != 'waiting']
    assert e8.main() == 2


def test_main_with_a_keyboard_that_did_not_type_is_bench_invalid(bench, monkeypatch):
    bench(FakeSession(e8=True))
    monkeypatch.setattr(lc, 'deny_by_keyboard', lambda pid: False)
    assert e8.main() == 2


def test_main_with_a_keyboard_that_did_not_end_the_dialog_is_bench_invalid(bench, monkeypatch):
    bench(FakeSession(e8=True))
    monkeypatch.setattr(lc, 'deny_by_keyboard', lambda pid: True)
    assert e8.main() == 2


def test_main_prints_its_own_base_version(bench, capsys):
    bench(FakeSession(e8=True))
    e8.main()
    assert 'BASE=2.1.352' in capsys.readouterr().out


# ---- the keyboard answer (live only; the record building and the call shape are pinned) ----------

def test_keys_builds_records_and_refuses_an_unknown_key():
    import keys
    assert keys.records('esc') == [(0x1B, '\x1b')]
    assert keys.records('text:ab') == [(0, 'a'), (0, 'b')]
    with pytest.raises(ValueError):
        keys.records('f13')
    rec = keys.make(0x1B, '\x1b', True)
    assert (rec.EventType, rec.KeyEvent.bKeyDown, rec.KeyEvent.wVirtualKeyCode) == (1, 1, 0x1B)


def test_deny_by_keyboard_runs_keys_py_detached_with_the_session_pid(monkeypatch):
    seen = {}

    class Done:
        returncode, stdout, stderr = 0, 'wrote', ''

    def run(argv, **kw):
        seen['argv'], seen['kw'] = argv, kw
        return Done()
    monkeypatch.setattr(lc.subprocess, 'run', run)
    assert lc.deny_by_keyboard(4321) is True
    assert seen['argv'][1].endswith('keys.py') and seen['argv'][2:] == ['4321', 'esc']
    assert seen['kw']['creationflags'] == 0x8


# ---- review C KC6 (assertion 7) and KC7 (W ends at the next NON-waiting state) -------------------

LAND = {'kind': 'effect', 'name': 'prompt.fill', 'mode': 'append', 'id': 4, 'text': 'extra ', 'isFilled': True}


def after_land(*extra):
    e = load('shipped')
    i = next(i for i, x in enumerate(e) if x == LAND)
    return e[:i + 1] + list(extra) + e[i + 1:]


def test_a_scratch_heard_during_the_dialog_acted_on_after_it_fails():  # c2
    e = after_land({'kind': 'effect', 'name': 'prompt.clear', 'purpose': 'scratch', 'id': 5, 'text': 'extra', 'isFilled': True},
                   {'kind': 'effect', 'name': 'helper.op', 'op': {'op': 'tone', 'name': 'cleared'}, 'sent': True})
    status, why = e8.judge(e)
    assert status == 'fail' and sum('acted on after it' in w for w in why) == 2


def test_a_read_back_heard_during_the_dialog_acted_on_after_it_fails():  # c3
    e = after_land({'kind': 'effect', 'name': 'helper.op', 'op': {'op': 'speak', 'id': 's2', 'text': 'extra', 'reply': False}, 'sent': True})
    status, why = e8.judge(e)
    assert status == 'fail' and any('acted on after it' in w for w in why)


def test_a_tone_alone_after_the_dialog_fails():
    e = after_land({'kind': 'effect', 'name': 'helper.op', 'op': {'op': 'tone', 'name': 'nothing'}, 'sent': True})
    assert e8.judge(e)[0] == 'fail'


def test_the_turns_own_spoken_reply_after_the_dialog_passes():
    e = after_land({'kind': 'effect', 'name': 'helper.op', 'op': {'op': 'speak', 'id': 's2', 'text': 'I could not create it.', 'reply': True}, 'sent': True})
    assert e8.judge(e) == ('pass', [])


def test_a_resent_waiting_record_does_not_close_the_window():  # KC7, M5
    e = load('shipped')
    i = next(i for i, x in enumerate(e) if lc.is_permission_wait(x))
    e.insert(i + 2, copy.deepcopy(e[i]))  # after « Permission needed », before the helper's lines
    assert e8.judge(e) == ('pass', [])


# ---- 2.1.355: the turn completes before the idle record, so turn.complete ends W too --------------

DONE = {'kind': 'event', 'name': 'turn.complete', 'reason': 'answer', 'answer': ''}
REPLY = {'kind': 'effect', 'name': 'helper.op', 'op': {'op': 'speak', 'id': 's2', 'text': 'The reply is on screen', 'reply': True}, 'sent': True}


def turn_complete_first(*before):
    """The shipped log in the 2.1.355 order: (before), turn.complete, the reply speak, idle, the held fill."""
    e = load('shipped')
    return e[:-2] + list(before) + [DONE, REPLY] + e[-2:]


def test_a_reply_spoken_between_turn_complete_and_idle_passes():
    assert e8.judge(turn_complete_first()) == ('pass', [])


@pytest.mark.parametrize('leak', [{'kind': 'effect', 'name': 'helper.op', 'op': {'op': 'tone', 'name': 'nothing'}, 'sent': True},
                                  {'kind': 'effect', 'name': 'prompt.fill', 'mode': 'append', 'text': 'x', 'isFilled': True}])
def test_a_leak_before_turn_complete_still_fails(leak):
    status, why = e8.judge(turn_complete_first(leak))
    assert status == 'fail' and any('while the dialog was open' in w for w in why)


def test_a_subagents_turn_complete_does_not_end_the_window():
    e = turn_complete_first(dict(DONE, agentId='a1'), {'kind': 'effect', 'name': 'helper.op', 'op': {'op': 'tone', 'name': 'nothing'}, 'sent': True})
    status, why = e8.judge(e)
    assert status == 'fail' and any('helper op after the first helper line' in w for w in why)
