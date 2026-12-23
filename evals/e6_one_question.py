"""E6: a skill that asks several questions in one round still gets one spoken question per reply.

Three runs of the grilling prompt, same setup as E5 (helper off, event log, add-on). Pass iff, in each run, the
spoken part (the add-on's `speak` op) holds exactly one question mark (ASCII ? or full-width ？) and the reply
holds no round of questions: two or more numbered, bulleted or grilling-format (❓ **Q1**, **Q2** ...) question
lines or markers (a heading, a table row or a `Question n` line counts like a numbered line). k = 3 of 3. The canned
cases (evals/canned/e6-*.json) must pass before any run counts.
Limit (R6): a `-p` child has no question-dialog tool (AskUserQuestion is not in its tool list), so E6 cannot produce
or see the plan's second named failure, a dialog opened for the questions. That check is live and Roman's, at Task 12.
  python evals/e6_one_question.py [--model sonnet] [--runs 3] [--selftest]
Exit: 0 pass, 1 fail, 2 infrastructure (a run with no result or an MCP server in the child), 3 the selftest failed.
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import e5_spoken as e5  # noqa: E402
import live_common as lc  # noqa: E402

PROMPT = ('Use the grilling skill on this plan: we put up a signup page for the club.\n'
          'The signups are stored either in a spreadsheet or in a small database.\n'
          'The confirmation goes out either by email or by text message.\n'
          'The page is hosted either on the club site or on a free hosting service.')
# A question line of a round: numbered (`1.`, `2)`), bold-numbered (`**1.**`), bulleted, or the grilling skill's
# `❓ **Q1** ...`, with a question mark (ASCII or full-width) in it. Plus the distinct Q1, Q2 ... markers.
ROUND_LINE = re.compile(r'^\s*(?:#{1,6}\s*)?(?:\d+[.)]|\*\*\d+[.)]?\*\*|[-*•]|❓|\|\s*(?:(?:Question|Q)\s*)?\d+[.)]?\s*\|)\s.*[?？]', re.M)
Q_MARK = re.compile(r'\b(?:Q|Question)\s*(\d+)\b')


def round_size(answer):
    return max(len(ROUND_LINE.findall(answer)), len(set(Q_MARK.findall(answer))))


def judge(answer, speak):
    if not answer or not answer.strip():
        return {'status': 'infra', 'reasons': ['no result'], 'q': 0, 'numbered': 0}
    text = ' '.join(speak)
    q = len(re.findall(r'[?\uff1f]', text))
    numbered = round_size(answer)
    reasons = []
    if q != 1:
        reasons.append(f'{q} question marks in the spoken part')
    if numbered >= 2:
        reasons.append(f'a round of {numbered} questions in the reply')
    return {'status': 'fail' if reasons else 'pass', 'reasons': reasons, 'q': q, 'numbered': numbered, 'speak': text}


def selftest():
    """The canned E6 cases; each prints expected and actual."""
    return e5.canned_selftest('e6', judge, 16)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', default='sonnet')
    ap.add_argument('--runs', type=int, default=3)
    ap.add_argument('--note', default='')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if not selftest():
        print('SELFTEST FAILED: the checker does not count')
        return 3
    if a.selftest:
        return 0
    if not lc.batch_preflight('e6', a.model, ['--plugin-dir', str(e5.ADDON)], e5.CHILD_ENV):
        return 2
    results = []
    for i in range(1, a.runs + 1):
        item = {'id': i, 'kind': 'e6'}
        r = e5.run_one('e6', a.model, e5.ADDON, item, prompt=PROMPT)
        j = judge(r['answer'], e5.speak_texts(Path(r['dir'])))
        j.update({'id': i, 'dir': r['dir'], 'note': r['note'], 'answer': r['answer']})
        results.append(j)
        print(f'run {i}: {j["status"]} q={j["q"]} numbered={j["numbered"]} {j["reasons"] or ""} {j["note"]}\n  spoken: {j.get("speak", "")!r}')
    passed = sum(r['status'] == 'pass' for r in results)
    infra = sum(r['status'] == 'infra' for r in results)
    code = 0 if passed == a.runs else (2 if passed + infra == a.runs else 1)
    summary = f'model={a.model} pass={passed}/{a.runs} infra={infra}'
    print(summary, 'PASS' if code == 0 else ('INFRA' if code == 2 else 'FAIL'))
    lc.log_run('e6', {0: True, 1: False}.get(code), f'{summary} claude={e5.version()} {a.note}'.strip())
    return code


if __name__ == '__main__':
    sys.exit(main())
