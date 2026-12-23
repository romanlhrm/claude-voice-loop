"""E4: « scratch that » empties the box of the dictated text, and the next send holds only what was said after (plan E4).

Needs `voice_submit` true in the config the add-on reads (a temporary copy of the add-on root that holds it, passed
as VOICE_LOOP_PLUGIN_DIR, as tools/recheck.ps1 does). Fake-helper session: utterance X, « scratch that », utterance Y, « send it ». Asserts (dictation_common.judge_e4):
one scratch clear holding X with isFilled true, a « cleared » tone, one submit and one transcript prompt that hold Y and
none of X's words. Exit 0 = pass, 1 = fail, 2 = BENCH INVALID.
"""
import sys

import dictation_common as dc

WRONG = 'Delete the quarterly invoices permanently.'
RIGHT = 'Reply with the single word four.'


def main():
    entries = [dc.ready(), dc.voice_gate(), dc.say(1, WRONG, 3), dc.cmd(2, 'scratch', 2), dc.say(3, RIGHT, 2), dc.cmd(4, 'send', 2)]
    return dc.run_session('e4', entries, lambda d: dc.wait_turns(d, 1), lambda events, prompts: dc.judge_e4(events, WRONG, RIGHT, prompts), 'scratch then send')


if __name__ == '__main__':
    sys.exit(main())
