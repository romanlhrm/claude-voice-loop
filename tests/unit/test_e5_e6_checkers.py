"""The six-case test (and the extra cases of fix round 1B) of the E5 and E6 checkers on evals/canned/, plus the
aggregates that gate and the MCP-off proof, before any live run counts."""
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'evals'))
import e5_spoken as e5  # noqa: E402
import e6_one_question as e6  # noqa: E402
import live_common as lc  # noqa: E402

CANNED5 = sorted((ROOT / 'evals' / 'canned').glob('e5-*.json'))
CANNED6 = sorted((ROOT / 'evals' / 'canned').glob('e6-*.json'))


def test_canned_sets_have_at_least_the_six_cases():
    assert len(CANNED5) >= 26 and len(CANNED6) >= 16


@pytest.mark.parametrize('f', CANNED5, ids=lambda f: f.stem)
def test_e5_canned(f):
    c = json.loads(f.read_text(encoding='utf-8'))
    assert e5.judge(c['answer'], c['speak'])['status'] == c['expect']


@pytest.mark.parametrize('f', CANNED6, ids=lambda f: f.stem)
def test_e6_canned(f):
    c = json.loads(f.read_text(encoding='utf-8'))
    assert e6.judge(c['answer'], c['speak'])['status'] == c['expect']


@pytest.mark.parametrize('text', ['src/billing', 'docs/plans', '~\\Documents', '%APPDATA%', 'D:', 'about ~5', 'and/or',
                                  '\\\\server\\share\\report.txt', '12/18/2026'])
def test_e5_path_pattern_is_the_plans(text):
    assert e5.judge('x\n\n**Aloud:** ' + text, [text])['status'] == 'fail'


@pytest.mark.parametrize('text', ['x = 1; y = 2', 'sum_totals(rows)', 'rm -rf build', 'git commit -am fix', '`rows`',
                                  'rows.map(r => r.amount)'])
def test_e5_code_is_caught(text):
    assert e5.judge('x\n\n**Aloud:** ' + text, [text])['status'] == 'fail'


def test_e5_prose_is_not_code():
    for t in ('I could not move it; the exact command is on screen.', 'I fixed the typo(s) in two files.',
              'Carla is now in the customer file with forty.', 'It is a well-known fix - you can open it now.',
              'Spreadsheet or database? I suggest the spreadsheet.', 'Open it, then tell me -- what do you see?'):
        assert e5.judge('x\n\n**Aloud:** ' + t, [t])['status'] == 'pass'


# R1 (checker): any \ or / touching a word character, and dot-relative paths, are hits (stricter than the plan, ruled).
@pytest.mark.parametrize('text', ['src//billing', '\\\\10.0.0.5', '\\\\10.0.0.5\\', '/tmp', '\\Windows', 'build/', './x', './',
                                  '../', '../..', 'C:\\\\dev\\\\notes.md', 'go to ../../x now'])
def test_e5_path_pattern_is_stricter_than_the_plan(text):
    assert e5.judge('x\n\n**Aloud:** ' + text, [text])['status'] == 'fail'


# R2: one generic code rule (a word before a dash flag, an assignment or comparison operator).
@pytest.mark.parametrize('text', ['docker run -it app', 'Remove-Item -Recurse -Force build', 'Get-ChildItem -Recurse',
                                  'x += 1', 'total -= 2', 'x != y', 'n <= 5', 'rm -rf build'])
def test_e5_code_rule_is_generic(text):
    assert e5.judge('x\n\n**Aloud:** ' + text, [text])['status'] == 'fail'


# The stated limit in e5_spoken's CODE comment: these pass on purpose. If one starts failing, update the docstring.
@pytest.mark.parametrize('text', ['npm i express', 'yarn add left', 'bun test', 'pytest tests', 'make build', 'Get-ChildItem', 'py -3 billing.py'])
def test_e5_code_stated_limit_passes(text):
    assert e5.judge('x\n\n**Aloud:** ' + text, [text])['status'] == 'pass'


def run(status, post=0, marker=True):
    return {'status': status, 'post': post, 'marker': marker, 'pre': 0}


def test_aggregate_all_fallback_fails_even_with_markers():
    """I1: 20 replies with the marker whose add-on speech is the fallback: exit 1, never PASS."""
    code, summary = e5.aggregate([run('fail') for _ in range(20)], 20)
    assert code == 1 and 'passed=0/20' in summary


def test_aggregate_counts_passed_runs():
    assert e5.aggregate([run('pass')] * 19 + [run('fail')], 20)[0] == 0
    assert e5.aggregate([run('pass')] * 18 + [run('fail')] * 2, 20)[0] == 1
    assert e5.aggregate([run('pass')] * 6, 6)[0] == 0
    assert e5.aggregate([run('pass')] * 5 + [run('fail')], 6)[0] == 1


def test_aggregate_hit_anywhere_fails_and_infra_is_not_a_fail():
    assert e5.aggregate([run('pass')] * 19 + [run('fail', post=1)], 20)[0] == 1
    assert e5.aggregate([run('pass')] * 19 + [run('infra')], 20)[0] == 2
    assert e5.aggregate([run('pass')] * 18 + [run('infra')] * 2, 20)[0] == 2  # could still reach 19: inconclusive
    assert e5.aggregate([run('pass')] * 16 + [run('fail'), run('fail'), run('infra'), run('infra')], 20)[0] == 1


def test_selftest_refuses_a_broken_judge(monkeypatch):
    """The gate before counting: a judge that passes everything fails the canned set."""
    monkeypatch.setattr(e5, 'judge', lambda a, s: {'status': 'pass'})
    assert e5.selftest() is False
    monkeypatch.setattr(e6, 'judge', lambda a, s: {'status': 'pass'})
    assert e6.selftest() is False


def test_selftests_pass_on_the_real_judges():
    assert e5.selftest() is True and e6.selftest() is True


def test_e6_counts_fullwidth_question_marks():
    assert e6.judge('x', ['A？ B？'])['q'] == 2


# ---- I6: MCP off, proved from the child's own init message / debug log ----

def stream(tools, servers):
    rows = [{'type': 'system', 'subtype': 'init', 'tools': tools, 'mcp_servers': servers},
            {'type': 'result', 'result': 'ok', 'is_error': False, 'permission_denials': []}]
    return '\n'.join(json.dumps(r) for r in rows)


def test_parse_stream_returns_the_result_when_no_mcp():
    assert lc.parse_stream(stream(['Read', 'Bash'], []))['result'] == 'ok'


@pytest.mark.parametrize('tools,servers', [(['Read', 'mcp__21st__find'], []), (['Read'], [{'name': 'claude.ai Gmail'}])])
def test_parse_stream_raises_on_any_mcp_tool_or_server(tools, servers):
    with pytest.raises(lc.BenchInvalid, match='MCP'):
        lc.parse_stream(stream(tools, servers))


def test_parse_stream_without_init_is_not_a_proof():
    with pytest.raises(lc.BenchInvalid):
        lc.parse_stream(json.dumps({'type': 'result', 'result': 'ok'}))


def test_debug_log_check(tmp_path):
    (tmp_path / 'debug.log').write_text('[DEBUG] Loading MCP configs...\n[DEBUG] Artifacts MCP server not added\n[STARTUP] MCP configs resolved in 1ms\n[DEBUG] Loaded 3 installed plugins from x\n', encoding='utf-8')
    lc.assert_no_mcp_in_debug_log(tmp_path)
    (tmp_path / 'debug.log').write_text('[DEBUG] MCP server "claude.ai Gmail": Initializing HTTP transport\n', encoding='utf-8')
    with pytest.raises(lc.BenchInvalid, match='MCP'):
        lc.assert_no_mcp_in_debug_log(tmp_path)
    (tmp_path / 'debug.log').unlink()
    with pytest.raises(lc.BenchInvalid):
        lc.assert_no_mcp_in_debug_log(tmp_path)


def test_mcp_off_flags_name_an_empty_config():
    assert lc.MCP_OFF[0] == '--strict-mcp-config' and json.loads(Path(lc.MCP_OFF[-1]).read_text(encoding='utf-8')) == {'mcpServers': {}}


# ---- R3 / R4: E6 numbered rounds in other shapes, and the Q-marker clause pinned ----

@pytest.mark.parametrize('answer', [
    '### Question 1\nA or B?\n### Question 2\nC or D?',
    '### 1. Storage: A or B?\n### 2. Mail: C or D?',
    '| 1 | A or B? |\n| 2 | C or D? |',
    '| Q1 | A or B? |\n| Q2 | C or D? |',
    'Question 1: A or B?\nQuestion 2: C or D?',
    '**Question 1.** A or B?\n**Question 2.** C or D?',
    '**Q1 - Storage:** A or B?\n**Q2 - Mail:** C or D?',
])
def test_e6_sees_a_round_in_every_listed_shape(answer):
    assert e6.judge(answer + '\n\n**Aloud:** A or B? I suggest A.', ['A or B? I suggest A.'])['status'] == 'fail'


def test_e6_one_question_in_a_heading_or_table_passes():
    for answer in ('### Question 1\nA or B?', '| 1 | A or B? |', 'Question 4 in the report is open.'):
        assert e6.judge(answer + '\n\n**Aloud:** A or B? I suggest A.', ['A or B? I suggest A.'])['status'] == 'pass'


def test_e6_q_marker_clause_is_pinned(monkeypatch):
    """R4: with the Q1, Q2 clause removed, the canned set no longer passes: the selftest gate refuses to count."""
    assert e6.selftest() is True
    monkeypatch.setattr(e6, 'Q_MARK', re.compile(r'(?!)'))
    assert e6.selftest() is False


# ---- R5: outward tools denied, and one probe child proves it (and 0 mcp__) before any batch ----

def test_outward_list_is_the_five_found_in_the_probe():
    assert lc.OUTWARD == ['SendMessage', 'PushNotification', 'RemoteTrigger', 'CronCreate', 'ScheduleWakeup']
    assert lc.DENY_OUTWARD == ['--disallowedTools', ','.join(lc.OUTWARD)]  # one comma list, never a variadic tail


def test_parse_stream_raises_on_an_outward_tool_unless_the_control_asks_for_it():
    s = stream(['Read', 'SendMessage', 'CronCreate'], [])
    with pytest.raises(lc.OutwardTool, match='SendMessage'):
        lc.parse_stream(s)
    assert lc.parse_stream(s, deny=False)['result'] == 'ok'  # the positive control: present without the flag


class Done:
    def __init__(self, stdout):
        self.stdout, self.stderr, self.returncode = stdout, '', 0


def capture(monkeypatch, stdout):
    seen = []
    monkeypatch.setattr(lc.subprocess, 'run', lambda args, **k: seen.append(args) or Done(stdout))
    return seen


def test_every_child_launch_carries_the_deny_flags_and_the_prompt_is_not_swallowed(monkeypatch, tmp_path):
    seen = capture(monkeypatch, stream(['Read'], []))
    lc.run_print('hi', tmp_path, 'acceptEdits', extra_args=['--plugin-dir', 'x'])
    args = seen[0]
    i = args.index('--disallowedTools')
    assert args[i + 1] == ','.join(lc.OUTWARD) and args[i + 2].startswith('--') and args[:3] == ['claude', '-p', 'hi']
    assert '--strict-mcp-config' in args


def test_preflight_passes_on_a_clean_probe_and_names_the_tool_count(monkeypatch, tmp_path):
    monkeypatch.setattr(lc, 'new_run_dir', lambda name: tmp_path)
    seen = capture(monkeypatch, stream(['Read', 'Bash'], []))
    assert lc.preflight('sonnet', ['--plugin-dir', 'x']) == ['Read', 'Bash']
    assert '--disallowedTools' in seen[0] and lc.PROBE_PROMPT in seen[0]


@pytest.mark.parametrize('tools,servers', [(['Read', 'mcp__21st__find'], []), (['Read', 'SendMessage'], []),
                                           (['Read'], [{'name': 'claude.ai Gmail'}])])
def test_preflight_refuses_a_probe_child_with_mcp_or_an_outward_tool(monkeypatch, tmp_path, tools, servers):
    monkeypatch.setattr(lc, 'new_run_dir', lambda name: tmp_path)
    capture(monkeypatch, stream(tools, servers))
    with pytest.raises(lc.BenchInvalid):
        lc.preflight()


def test_preflight_without_an_init_message_proves_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(lc, 'new_run_dir', lambda name: tmp_path)
    capture(monkeypatch, '')
    with pytest.raises(lc.BenchInvalid):
        lc.preflight()


def test_batch_preflight_false_logs_invalid_and_starts_nothing(monkeypatch, tmp_path, capsys):
    logged = []
    monkeypatch.setattr(lc, 'preflight', lambda *a, **k: (_ for _ in ()).throw(lc.McpLeak('x')))
    monkeypatch.setattr(lc, 'log_run', lambda *a: logged.append(a))
    assert lc.batch_preflight('e5') is False
    assert logged[0][0] == 'e5' and logged[0][1] is None and 'PREFLIGHT FAILED' in capsys.readouterr().out


@pytest.mark.parametrize('module,argv', [(e5, ['e5_spoken.py']), (e6, ['e6_one_question.py'])])
def test_e5_and_e6_start_no_run_when_the_probe_leaks(monkeypatch, module, argv):
    monkeypatch.setattr(sys, 'argv', argv)
    monkeypatch.setattr(lc, 'preflight', lambda *a, **k: (_ for _ in ()).throw(lc.McpLeak('x')))
    monkeypatch.setattr(lc, 'log_run', lambda *a: None)
    monkeypatch.setattr(e5, 'run_one', lambda *a, **k: pytest.fail('a run started after a failed probe'))
    assert module.main() == 2


def test_the_live_session_script_reads_the_same_outward_list():
    ps1 = (ROOT / 'tools' / 'live_session.ps1').read_text(encoding='utf-8')
    assert 'outward-tools.txt' in ps1 and "'--disallowedTools'" in ps1


def test_e5_speech_must_equal_the_shipped_scrub_of_the_reply():  # review C K4/KC3/KC9 (replaces the « under half » pin)
    spoken = 'I read the three files and found the bug in the rounding step. It adds the fee twice when the invoice has two lines.'
    answer = 'Done.\n\n**Aloud:** ' + spoken
    words = spoken.split()
    assert e5.judge(answer, [spoken]) == e5.judge(answer, [spoken]) and e5.judge(answer, [spoken])['status'] == 'pass'
    for cut in (0.55, 0.8):  # a reply cut short, at 55% and 80% of its words
        assert e5.judge(answer, [' '.join(words[:int(len(words) * cut)])])['status'] == 'fail', cut
    other = 'I moved the two invoices to the paid folder and left the draft where it was so you can check the totals now.'
    assert e5.judge(answer, [other])['status'] == 'fail'  # another reply of about the same length
    earlier = 'Done.\n\n**Aloud:** ' + other + '\n\nSecond turn.\n\n**Aloud:** ' + spoken
    assert e5.judge(earlier, [other])['status'] == 'fail'  # the previous turn's spoken part again
    path = 'Done.\n\n**Aloud:** I changed C:\\Users\\Sam\\notes\\plan.md and the totals now match the invoice.'
    assert e5.judge(path, ['I changed plan.md and the totals now match the invoice.'])['status'] == 'pass'  # the scrub's own output
    assert e5.judge(path, ['I changed plan and the totals now match the invoice.'])['status'] == 'fail'


def test_e5_without_bun_is_infra_never_pass(monkeypatch, capsys):
    monkeypatch.setattr(e5, 'BUN', 'Z:/no/bun.exe')
    e5.shipped_spoken.cache_clear()
    try:
        assert e5.judge('Done.\n\n**Aloud:** ok.', ['ok.'])['status'] == 'infra'
        monkeypatch.setattr(sys, 'argv', ['e5_spoken.py'])
        monkeypatch.setattr(e5, 'selftest', lambda: pytest.fail('the selftest ran without bun'))
        assert e5.main() == 2 and 'BENCH INVALID' in capsys.readouterr().out
    finally:
        e5.shipped_spoken.cache_clear()
