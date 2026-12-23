"""E3: « send it » sends exactly the box, once, and nothing of it stays for the next prompt (plan E3 row).

Needs `voice_submit` true in the config the add-on reads (a temporary copy of the add-on root that holds it, passed
as VOICE_LOOP_PLUGIN_DIR, as tools/recheck.ps1 does). Fake-helper session: utterance 1, « send it », [turn completes], utterance 2, « send it », [turn completes],
« send it » on the empty box. Asserts (dictation_common.judge_e3), per send: a send clear with isFilled true holding
the utterance, then exactly one prompt.submit whose text equals the clear's text and the matching transcript prompt,
one ok submit result; the second prompt holds none of the first's text; no submit without a « send it »; the empty-box
send gives the « nothing » tone and no clear or submit. « please send it to Marc » (mid-sentence) is the helper's
(tests/unit/test_commands.py). Exit 0 = pass, 1 = fail, 2 = BENCH INVALID.
"""
import sys

import dictation_common as dc
import live_common as lc

SENT = ['Reply with the single word one.', 'Reply with the single word two.']


def drive(d):
    dc.wait_turns(d, 1)
    (d / 'turn1.flag').write_text('1', encoding='utf-8')
    dc.wait_turns(d, 2)
    (d / 'turn2.flag').write_text('1', encoding='utf-8')
    lc.wait_for(d, lambda e: e.get('kind') == 'effect' and e.get('name') == 'helper.op' and (e.get('op') or {}).get('name') == 'nothing', 60)


def main():
    entries = [dc.ready(), dc.voice_gate(), dc.say(1, SENT[0], 3), dc.cmd(2, 'send', 1), {'wait_for': 'turn1.flag', 'timeout_s': 300},
               dc.say(3, SENT[1], 1), dc.cmd(4, 'send', 1), {'wait_for': 'turn2.flag', 'timeout_s': 300}, dc.cmd(5, 'send', 1)]
    return dc.run_session('e3', entries, drive, lambda events, prompts: dc.judge_e3(events, SENT, prompts), 'two sends and an empty one')


if __name__ == '__main__':
    sys.exit(main())
