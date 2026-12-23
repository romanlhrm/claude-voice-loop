"""E1: three utterances land in the box in order, once each, none sent; « read it back » says the box (plan E1 row).

A session with the fake helper (no sound, no models): three `text` lines, then the `readback` command. Needs no
`voice_submit`. Asserts (dictation_common.judge_e1): three prompt.fill appends with strictly increasing ids, isFilled,
texts equal to the heard texts in order; no prompt.clear, no replace, no prompt.submit; no user prompt in the
transcript; the read-back speaks the three texts joined, once each, in order. « Typed text kept » needs a key: Roman,
live. Exit 0 = pass, 1 = fail, 2 = BENCH INVALID.
"""
import sys
import time

import dictation_common as dc
import live_common as lc

TEXTS = ['First note about the invoices.', 'Second note about the delivery dates.', 'Third note about the payment terms.']


def drive(d):
    # the script plays about 9 s after voice on, then the read-back speaks; judge_e1 reads both (l.50, l.68) and decides on the text
    if not lc.wait_for(d, lambda e: e.get('name') == 'helper.line' and (e.get('line') or {}).get('ev') == 'cmd' and (e.get('line') or {}).get('name') == 'readback', 60):
        raise lc.BenchInvalid('the read-back line never reached the add-on in 60 s')
    end = time.time() + 20
    while time.time() < end:
        events = lc.read_events(d)
        last = max(i for i, l in dc.helper_lines(events) if l.get('name') == 'readback')
        if [o for i, o in dc.ops(events, 'speak') if i > last]:
            return
        time.sleep(1)
    raise lc.BenchInvalid('nothing spoken after the read-back in 20 s')


def main():
    entries = [dc.ready(), dc.voice_gate(), *[dc.say(i + 1, t, after=3 if i == 0 else 2) for i, t in enumerate(TEXTS)], dc.cmd(4, 'readback', after=2)]
    return dc.run_session('e1', entries, drive, lambda events, prompts: dc.judge_e1(events, TEXTS, prompts), 'three utterances and a read-back')


if __name__ == '__main__':
    sys.exit(main())
