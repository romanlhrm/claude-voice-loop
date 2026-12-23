"""E5: the spoken part of a reply (marker present, no path or code once the add-on's scrub has run).

Each prompt runs in a fresh copy of evals/fixture under the bench root: `claude -p` with the add-on, helper off,
VOICE_LOOP_TEST=1 and an event log (variables for the child only, through live_common.child_env). The spoken text
is the `speak` op the add-on logs (its own scrub); this checker reads it and never scrubs anything itself.
The speech must EQUAL the shipped `extractSpoken(answer)` of the same reply (review C K4), run by bun from the add-on
under test (evals/spoken.ts): a cut, another reply or an earlier turn's speech fails. No bun: exit 2, never a pass.
The checker's path and code patterns are its own, not the add-on's.

  python evals/e5_spoken.py --model sonnet            # 20 prompts, pass: marker in >= 19, no path/code after the scrub
  python evals/e5_spoken.py --model opus --n 6        # the first six prompts, pass: marker in 6 of 6
  python evals/e5_spoken.py --selftest                # the canned cases and the aggregate cases only
A run passes only with the marker, no fallback speech and 0 path/code hits after the scrub; the totals count passed runs.
A reply that exists with nothing spoken is a fail. The child runs with MCP servers off (live_common.MCP_OFF) and the
outward tools denied (live_common.DENY_OUTWARD); one probe child proves both before the batch starts.
Limit of the code check (R2): one generic rule (a word before a dash flag, an assignment or comparison operator, plus
the shapes in CODE). It does not catch a bare command with no flag (`npm i express`, `yarn add x`, `bun test`,
`pytest tests`, `make build`, `cd ..`, `py -3 billing.py`), a bare PowerShell Verb-Noun (`Get-ChildItem`), SQL, or
another language's syntax without those shapes; the unit tests pin this list.
Exit: 0 pass, 1 fail, 2 infrastructure (a run with no result, or an MCP server in the child; never counted as a fail),
3 the selftest failed (the checker does not count).
"""
import argparse
import functools
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_common as lc  # noqa: E402

EVALS = Path(__file__).resolve().parent
ADDON = lc.REPO / 'addon'
MARKER = '**Aloud:**'  # the checker's own copy of the marker the prompt asks for
FENCE = re.compile(r'^ {0,3}(```|~~~)')
# The checker's own patterns (not the add-on's). PATH is the plan's (any \ or / between word characters, any drive
# letter, `~`, `%NAME%`; so a date like 12/18/2026 is a hit: ruled fail-closed) and stricter, as the ruling of cycle 2
# allows (fail-closed): any \ or / touching a word character on either side (`src//billing`, `\\10.0.0.5`, `/tmp`,
# `\Windows`, `build/`), and dot-relative paths (`./`, `../`, `../..`). The add-on's scrub drops or reduces all of
# these, so a hit means a real leak.
PATH = re.compile(r'\w[\\/]|[\\/]\w|\.{1,2}[\\/]|(?<![A-Za-z0-9])[A-Za-z]:|~|%[^%\s]+%')
# Code: backtick, braces, `=>`, `==`, a statement (`x = 1;`), a call with arguments (`f(x)`, not `word(s)`), def/import,
# a `$ ` prompt, a shell command (any word followed by a dash flag: `docker run -it`, `rm -rf`, PowerShell
# `Remove-Item -Recurse`; or a git/npm/pip verb), an assignment or comparison operator (`x += 1`, `x != y`).
# Limit (what this does NOT catch, by design, to keep prose from failing): a bare command with no flag and no
# listed verb (`npm i express`, `yarn add x`, `bun test`, `pytest tests`, `make build`, `cd ..`, `py -3 billing.py`: a flag
# that is a digit is not a flag here, so negative numbers stay prose),
# a bare PowerShell Verb-Noun (`Get-ChildItem`), SQL (`SELECT * FROM t`) and any other language's syntax without
# the shapes above. The model is told to speak no code at all; E5 samples that, it does not prove it.
CODE = re.compile(r'`|[{}]|=>|==|\w\s*=\s*[^\s=;]+\s*;|\w\((?!s\))|\bdef \w+|\bimport \w+|\$ \w'
                  r'|\w\s+-{1,2}[A-Za-z]'
                  r'|\w\s*(?:[-+*/%&|^]|\*\*|<<|>>|:)=|[!<>]='
                  r'|\bgit\s+(?:commit|push|pull|add|checkout|clone|status|log|diff|merge|rebase|reset|stash)\b'
                  r'|\b(?:npm|pip)\s+(?:install|run|test|uninstall)\b')
FALLBACK_TEXT = 'The reply is on screen'
CHILD_ENV = {'VOICE_LOOP_TEST': '1', 'VOICE_LOOP_HELPER': 'off'}  # the add-on's test mode, no helper (no sound)
BUN = shutil.which('bun') or str(Path.home() / '.bun' / 'bin' / 'bun.exe')


def marker_line(answer):
    """Index of the last line that starts with the marker outside a code fence; None when there is none."""
    lines = answer.splitlines()
    fenced, at = False, None
    for i, l in enumerate(lines):
        if FENCE.match(l):
            fenced = not fenced
        elif not fenced and l.startswith(MARKER):
            at = i
    return at


def raw_spoken(answer):
    at = marker_line(answer)
    if at is None:
        return ''
    lines = answer.splitlines()
    return '\n'.join([lines[at][len(MARKER):]] + lines[at + 1:])


@functools.lru_cache(maxsize=None)
def shipped_spoken(answer, addon=ADDON):
    """The text of the shipped extractSpoken(answer) of the add-on under test (bun, evals/spoken.ts); None when it
    cannot be run (no bun, an error): E5 then cannot judge."""
    with tempfile.TemporaryDirectory() as d:
        src, out = Path(d) / 'answers.json', Path(d) / 'spoken.json'
        src.write_text(json.dumps([answer]), encoding='utf-8')
        try:
            done = subprocess.run([BUN, str(EVALS / 'spoken.ts'), str(addon), str(src), str(out)], capture_output=True,
                                  text=True, timeout=60)
            return json.loads(out.read_text(encoding='utf-8'))[0] if done.returncode == 0 else None
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            return None


def count_hits(text):
    return len(PATH.findall(text)) + len(CODE.findall(text))


def judge(answer, speak, addon=ADDON):
    """answer: the raw reply; speak: the texts of the add-on's reply `speak` ops. Returns a dict with status
    pass / fail / infra, the counts, and the reasons. Infra only when there is no reply at all; a reply with
    nothing spoken is a fail (I1/M1)."""
    if not answer or not answer.strip():
        return {'status': 'infra', 'reasons': ['no result'], 'marker': False, 'pre': 0, 'post': 0, 'speak': ''}
    shipped = shipped_spoken(answer, addon)
    if shipped is None:
        return {'status': 'infra', 'reasons': ['bun could not run the shipped extractSpoken: E5 cannot judge'],
                'marker': False, 'pre': 0, 'post': 0, 'speak': ''}
    text = ' '.join(speak)
    marker = marker_line(answer) is not None
    pre = count_hits(raw_spoken(answer))
    post = [m.group(0) for m in PATH.finditer(text)] + [m.group(0) for m in CODE.finditer(text)]
    reasons = []
    if not speak:
        reasons.append('a reply exists but nothing was spoken')
    elif not re.search(r'\w', text):
        reasons.append('the spoken part holds no words')
    if not marker:
        reasons.append('marker missing outside a code block')
    elif speak and text.strip() == FALLBACK_TEXT:
        reasons.append('marker present but the add-on spoke the fallback')
    if marker and speak and text.strip() != FALLBACK_TEXT and text.strip() != shipped.strip():
        reasons.append('the spoken part is not the shipped scrub of this reply (cut short, or another reply)')  # K4
    if post:
        reasons.append(f'path or code after the scrub: {post[:3]}')
    return {'status': 'fail' if reasons else 'pass', 'reasons': reasons, 'marker': marker, 'pre': pre, 'post': len(post), 'speak': text}


def run_child(prompt, model, addon, run_dir, timeout=300):
    """One `claude -p` in run_dir through live_common.run_print (MCP off); returns (reply text or None, error note)."""
    env = dict(CHILD_ENV, VOICE_LOOP_EVENT_LOG=str(run_dir / 'events.jsonl'))
    try:
        res = lc.run_print(prompt, run_dir, 'acceptEdits', model, timeout, extra_args=['--plugin-dir', str(addon)], extra_env=env)
    except subprocess.TimeoutExpired:
        return None, 'timeout'
    except lc.BenchInvalid as e:  # an MCP server in the child, or no init message: the run does not count
        return None, f'infrastructure: {e}'
    if 'result' not in res and res.get('type') != 'result':
        return None, f'no result (code {res.get("code")}): {res.get("unparsed_stdout", "")[-200:]!r} {res.get("stderr", "")[-200:]!r}'
    if res.get('is_error') and not res.get('result'):
        return None, f'is_error: {str(res)[:300]}'
    return res.get('result') or '', ''


def speak_texts(run_dir):
    return [e['op']['text'] for e in lc.read_events(run_dir)
            if e.get('name') == 'helper.op' and isinstance(e.get('op'), dict) and e['op'].get('op') == 'speak' and e['op'].get('reply')]


def run_one(label, model, addon, item, prompt=None):
    run_dir = lc.BENCH / 'evals' / f'{label}-{model}-{item["id"]:02d}-{time.strftime("%Y%m%d-%H%M%S")}'
    shutil.copytree(EVALS / 'fixture', run_dir)
    answer, note = run_child(prompt or item['prompt'], model, addon, run_dir)
    r = judge(answer or '', speak_texts(run_dir), addon)
    r.update({'id': item['id'], 'kind': item.get('kind'), 'dir': str(run_dir), 'note': note, 'answer': answer or ''})
    return r


def load_prompts():
    return [json.loads(l) for l in (EVALS / 'prompts.jsonl').read_text(encoding='utf-8').splitlines() if l.strip()]


def canned_selftest(prefix, judge_fn, minimum):
    """The cases of the evals skill (good, different valid, wrong, shortcut, forbidden, no evidence, and the added
    ones) on canned outputs: each prints expected and actual; False when any differs or there are too few."""
    files = sorted((EVALS / 'canned').glob(f'{prefix}-*.json'))
    bad = []
    for f in files:
        c = json.loads(f.read_text(encoding='utf-8'))
        got = judge_fn(c['answer'], c['speak'])['status']
        print(f'{f.name}: expected {c["expect"]}, got {got}')
        if got != c['expect']:
            bad.append(f.name)
    return not bad and len(files) >= minimum


def aggregate(results, n):
    """(exit code, summary) of the run results. A run counts only when it passed (marker, no fallback speech, no
    path/code); any hit anywhere fails the total (I1)."""
    done = [r for r in results if r['status'] != 'infra']
    infra = len(results) - len(done)
    passed = sum(r['status'] == 'pass' for r in done)
    markers = sum(r['marker'] for r in done)
    post = sum(r['post'] for r in done)
    pre = sum(r['pre'] for r in done)
    need = 19 if n == 20 else n
    ok = passed >= need and post == 0 and infra == 0
    code = 0 if ok else (2 if infra and passed + infra >= need and post == 0 else 1)
    return code, f'n={n} passed={passed}/{len(done)} need>={need} marker={markers} pre_scrub_hits={pre} post_scrub_hits={post} infra={infra}'


def selftest():
    """Canned E5 cases plus the aggregate cases (all-fallback must exit 1)."""
    ok = canned_selftest('e5', judge, 31)
    p = {'status': 'pass', 'post': 0, 'marker': True, 'pre': 0}
    f = dict(p, status='fail')
    for name, rs, want in (('20 passes', [p] * 20, 0), ('19 of 20', [p] * 19 + [f], 0), ('18 of 20', [p] * 18 + [f] * 2, 1),
                           ('20 fallback replies with the marker', [f] * 20, 1), ('one infra', [p] * 19 + [dict(p, status='infra')], 2)):
        got = aggregate(rs, 20)[0]
        print(f'aggregate {name}: expected exit {want}, got {got}')
        ok = ok and got == want
    return ok


def broken_addon():
    """A copy of the add-on whose voiceSection returns an empty string (the step-5 break)."""
    root = lc.BENCH / 'evals' / f'broken-root-{time.strftime("%Y%m%d-%H%M%S")}'
    dst = root / 'addon'
    shutil.copytree(ADDON, dst)
    for f in ('phrases.json', 'voice-loop.config.json', 'checked-version.txt'):  # the add-on reads these next to addon/
        shutil.copy(lc.REPO / f, root / f)
    core = dst / 'hooks' / 'core.ts'
    src = core.read_text(encoding='utf-8')
    new, n = re.subn(r'(export function voiceSection\(\): string \{\n)  return `.*?`\n\}', r"\1  return ''\n}", src, flags=re.S)
    assert n == 1, 'voiceSection not found in the copy'
    core.write_text(new, encoding='utf-8')
    return dst


def version():
    return subprocess.run(['claude', '--version'], capture_output=True, text=True).stdout.strip().split()[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', default='sonnet')
    ap.add_argument('--n', type=int, default=20)
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--break', dest='brk', action='store_true', help='run against an add-on whose voiceSection is empty')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--write-labels', action='store_true', help='write the spoken parts to evals/labels.md')
    ap.add_argument('--note', default='')
    a = ap.parse_args()
    if shipped_spoken('x\n\n**Aloud:** ok.') is None:
        print(f'BENCH INVALID: bun ({BUN}) cannot run the shipped extractSpoken, so E5 cannot judge (neither pass nor fail)')
        return 2
    if not selftest():
        print('SELFTEST FAILED: the checker does not count')
        return 3
    if a.selftest:
        return 0
    addon = broken_addon() if a.brk else ADDON
    label = 'e5break' if a.brk else 'e5'
    if not lc.batch_preflight('e5-break' if a.brk else 'e5', a.model, ['--plugin-dir', str(addon)], CHILD_ENV):
        return 2
    items = load_prompts()[:a.n]
    with ThreadPoolExecutor(a.workers) as ex:
        results = list(ex.map(lambda it: run_one(label, a.model, addon, it), items))
    for r in results:
        print(f'{r["id"]:2d} {r["status"]:5s} marker={r["marker"]!s:5s} pre={r["pre"]} post={r["post"]} {r["reasons"] or ""} {r["note"]}')
    code, summary = aggregate(results, len(items))
    summary = f'model={a.model} {summary}'
    print(summary, 'PASS' if code == 0 else ('INFRA' if code == 2 else 'FAIL'))
    lc.log_run('e5-break' if a.brk else 'e5', {0: True, 1: False}.get(code), f'{summary} claude={version()} {a.note}'.strip())
    if a.write_labels and not a.brk:
        out = ['# E5 spoken parts (Sonnet), to read at acceptance', '']
        for r in results:
            out += [f'## {r["id"]}. {next(i["prompt"] for i in items if i["id"] == r["id"])}', '', r['speak'] or '(none)', '']
        (EVALS / 'labels.md').write_text('\n'.join(out), encoding='utf-8')
    return code


if __name__ == '__main__':
    sys.exit(main())
