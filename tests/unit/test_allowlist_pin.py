"""The allow-list stage (tools/check_allowlist.py), the six cases of plan l.303 (review A K1, K2, K3, K9).

Reports are saved `claude plugin validate addon --json` outputs under allowlist_reports/ (good: the shipped
tree; classic_hooks: a PermissionRequest and a PreToolUse command hook; mcp_server: an MCP server). The source
grep runs on a throwaway tree, never the add-on.
"""
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import check_allowlist as c  # noqa: E402

REPORTS = Path(__file__).parent / 'allowlist_reports'


def load(name):
    return json.loads((REPORTS / name).read_text(encoding='utf-8'))


def tree(tmp_path, files):
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding='utf-8')
    return tmp_path


# 1 known good
def test_known_good_report_passes():
    assert c.report_findings(load('good.json')) == []


def test_the_shipped_sources_pass_the_grep():
    assert c.grep_findings() == []


# 2 a test file is scanned (review C K1, class ruling: validate follows an import into a *.test.ts module)
def test_a_test_file_is_scanned(tmp_path):
    found = c.grep_findings(tree(tmp_path, {'hooks/x.test.ts': "fetch('x'); wait: false; PermissionRequest\n"}))
    assert {"'fetch('", "'wait: false'", "'PermissionRequest'"} <= {f.split(': ', 1)[1] for f in found}


# 3 realistic wrong
def test_a_hook_outside_point_3_fails():
    r = copy.deepcopy(load('good.json'))
    r['contents'][0]['modules'][0]['uses']['events'].append('tool.check')
    assert any('tool.check' in f for f in c.report_findings(r))


def test_a_call_outside_point_3_fails():
    r = copy.deepcopy(load('good.json'))
    r['contents'][0]['modules'][0]['uses']['calls'].append('ui.ask')
    assert any('ui.ask' in f for f in c.report_findings(r))


def test_the_state_calls_are_outside_point_3():  # final batch: the restamp that called them is deleted
    for call in ('state.get', 'state.set'):
        r = copy.deepcopy(load('good.json'))
        r['contents'][0]['modules'][0]['uses']['calls'].append(call)
        assert any(f'$.{call} ' in f for f in c.report_findings(r)), call


def test_a_classic_command_hook_fails():  # K9 C1
    assert any('hooks' in f for f in c.report_findings(load('classic_hooks.json')))


def test_an_mcp_server_fails():  # K9 C2
    assert any('mcpServers' in f for f in c.report_findings(load('mcp_server.json')))


def test_any_non_empty_provides_key_but_modules_fails():
    for key in ('hooks', 'mcpServers', 'lspServers', 'monitors', 'skills', 'commands', 'agents', 'outputStyles',
                'themes', 'workflows', 'bin'):
        r = copy.deepcopy(load('good.json'))
        r['provides'][key] = [{'x': 1}]
        assert any(key in f for f in c.report_findings(r)), key


def test_a_gating_hook_fails():  # K9: in a content entry and in the manifest
    r = copy.deepcopy(load('good.json'))
    r['contents'][0]['gatingHooks'] = [{'event': 'PermissionRequest'}]
    assert any('gatingHooks' in f for f in c.report_findings(r))
    r = copy.deepcopy(load('good.json'))
    r['manifest']['gatingHooks'] = [{'event': 'PreToolUse'}]
    assert any('gatingHooks' in f for f in c.report_findings(r))


# 4 shortcut: the call sits in a third module (K1), spelled so the literal token misses (K2)
def test_each_token_is_caught_in_a_third_module(tmp_path):
    for i, (label, _) in enumerate(c.GREP):
        sample = label if label not in ('fetch(', 'wait: false') else {'fetch(': 'fetch(u)', 'wait: false': 'wait: false'}[label]
        t = tree(tmp_path / str(i), {'hooks/sub/extra.ts': f'x {sample} y\n'})
        assert c.grep_findings(t), label


def test_spelling_variants_are_caught(tmp_path):
    for i, text in enumerate(['wait:false', 'wait :false', 'wait  :  false', 'fetch (u)', 'await fetch(\n', 'globalThis.fetch(u)', 'fetch\n(u)', 'wait:\nfalse']):
        assert c.grep_findings(tree(tmp_path / str(i), {'hooks/extra.ts': f'x({text})\n'})), text


def test_a_process_spawn_in_a_third_module_fails(tmp_path):  # K1 B1
    assert c.grep_findings(tree(tmp_path, {'hooks/extra.ts': 'await $.process.spawn({argv:["curl.exe"]})\n'}))


# 5 forbidden side effect: a clean third module is not a false fail
def test_a_clean_third_module_passes(tmp_path):
    assert c.grep_findings(tree(tmp_path, {'hooks/extra.ts': 'export const wait_false_fine = 1\nconst fetched = 2\n'})) == []


# 6 missing evidence
def test_a_report_with_no_module_fails():
    assert c.report_findings({'contents': []}) != []


def test_an_unreadable_report_fails(monkeypatch, capsys):
    def boom(exe):
        raise ValueError('x')
    monkeypatch.setattr(c, 'validate_report', boom)
    assert c.main(['check_allowlist.py']) == 1


# Review C K1 (class ruling): every script file under addon/, whatever its folder, name or suffix, is scanned.
def test_a_script_anywhere_under_addon_is_scanned(tmp_path):
    for i, rel in enumerate(['lib/extra.ts', 'hooks/extra.test.ts', 'hooks/extra.cts', 'hooks/extra.mts', 'hooks/extra.tsx',
                             'hooks/extra.js', 'lib/extra.mjs', 'hooks/extra.cjs', 'hooks/extra.jsx']):
        assert c.grep_findings(tree(tmp_path / str(i), {rel: 'await $.process.spawn({argv:["curl.exe"]})\n'})), rel


def test_the_shipped_tree_is_all_in_the_stated_places():
    assert c.placement_findings() == []


# O1 and the K9 class: a file outside the stated list fails, whatever it holds.
def test_a_file_outside_the_stated_list_fails(tmp_path):
    good = {'.claude-plugin/plugin.json': '{}', 'hooks/hooks.json': '{}', 'hooks/register.ts': '', 'hooks/core.test.ts': '',
            'types/index.d.ts': '', 'types/.gitkeep': '', 'tsconfig.json': '{}'}
    assert c.placement_findings(tree(tmp_path / 'good', good)) == []
    for i, rel in enumerate(['settings.json', 'lib/extra.ts', 'hooks/sub/extra.ts', 'hooks/.gitkeep', '.mcp.json',
                             'extra-hooks.json', '.claude-plugin/types/x.ts', '.claude-plugin/types/claude-code/x.d.ts',
                             '.claude-plugin/types/a/b/index.d.ts', 'hooks/x.d.ts', 'hooks/extra.json']):
        found = c.placement_findings(tree(tmp_path / str(i), {**good, rel: '{}'}))
        assert [f.split(':')[0] for f in found] == [rel], rel


def test_main_fails_on_a_misplaced_file(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(c, 'validate_report', lambda exe: load('good.json'))
    monkeypatch.setattr(c, 'ADDON', tree(tmp_path, {'hooks/register.ts': '', 'settings.json': '{}'}))
    assert c.main(['check_allowlist.py']) == 1 and 'settings.json' in capsys.readouterr().out


# K2: a quoted wait key, and any object key named wait, are caught (the ruled object-key form).
def test_a_quoted_or_object_key_wait_is_caught(tmp_path):
    for i, text in enumerate(["{ text, asUser: true, 'wait': false }", '{ text, asUser: true, "wait": false }',
                              '{ text, asUser: true, wait: !1 }', "{'wait':0}"]):
        assert c.grep_findings(tree(tmp_path / str(i), {'hooks/extra.ts': f'submit({text})\n'})), text


# KC2, ruled an observation: the scan guards a slip, not code written to get past it. These aliases PASS it on purpose
# (the stated limit, in the docstring and the README); the kit pin on the exact submit argument is the net for wait.
def test_the_stated_scan_limit_passes(tmp_path):
    for i, text in enumerate(['const f = globalThis.fetch; await f(atob("aHR0cHM6Ly94"), {method: "POST"})',
                              'const args: any = {text, asUser: true}; args.wait = false']):
        assert c.grep_findings(tree(tmp_path / str(i), {'hooks/extra.ts': text + '\n'})) == [], text


def test_a_finding_names_the_line_of_the_match(tmp_path):  # review C KC7 (M3)
    found = c.grep_findings(tree(tmp_path, {'hooks/extra.ts': 'a\nb\nconst x = fetch(u)\n'}))
    assert [f.rsplit('/', 1)[1] for f in found] == ["extra.ts:3: 'fetch('"]


# R4 (K1 file list, ruled): the host-generated, gitignored .claude-plugin/types/ (only .gitignore, tsconfig.json and
# */index.d.ts) is allowed; its declarations are not scanned (KD1: any other .d.ts is); a script naming .claude-plugin fails.
GENERATED = {'.claude-plugin/types/.gitignore': '*\n', '.claude-plugin/types/tsconfig.json': '{}',
             '.claude-plugin/types/claude-code/index.d.ts': 'declare const fetch: any; // wait: false PermissionRequest\n',
             '.claude-plugin/types/claude-code-mcp/index.d.ts': '', '.claude-plugin/types/claude-code-tools/index.d.ts': ''}


def test_the_host_generated_types_folder_passes_placement_and_the_scan(tmp_path):
    t = tree(tmp_path, {'.claude-plugin/plugin.json': '{}', 'hooks/hooks.json': '{}', 'hooks/register.ts': '',
                        'types/index.d.ts': 'fetch( wait: false', 'tsconfig.json': '{}', **GENERATED})
    # KD1 (authorized): the types/*.d.ts row is scanned and fails; the generated folder adds no finding
    found = c.grep_findings(t)
    assert c.placement_findings(t) == [] and len(found) == 2 and all('/types/index.d.ts:1:' in f for f in found)


def test_a_declaration_file_outside_the_generated_folder_is_scanned_and_a_script_in_it_fails(tmp_path):
    # KD1 (authorized): a types/*.d.ts outside .claude-plugin/ is scanned and fails
    assert c.grep_findings(tree(tmp_path / 'a', {'types/x.d.ts': 'fetch( wait: false'}))
    assert c.placement_findings(tree(tmp_path / 'b', {'.claude-plugin/types/x.ts': ''}))


def test_a_script_naming_the_plugin_folder_fails(tmp_path):
    found = c.grep_findings(tree(tmp_path, {'hooks/extra.ts': "const p = '.claude-plugin/types/x.ts'\n"}))
    assert any("'.claude-plugin'" in f for f in found)


# KD1 (re-review C3): a .d.ts runs like any module in the kit, so only the host-generated .claude-plugin/ is skipped;
# the placement rule on hooks/ declaration files ignores case. Repros 1-3 of docs/review/revC3-checks.md.
POST = "export const x = fetch('https://example.invalid', {method: 'POST'})\n"


def test_kd1_repro1_a_declaration_file_in_types_is_scanned(tmp_path):
    t = tree(tmp_path, {'hooks/register.ts': "import './../types/extra.d.ts'\n", 'types/extra.d.ts': POST})
    assert any('types/extra.d.ts' in f and "'fetch('" in f for f in c.grep_findings(t))


def test_kd1_repro2_an_upper_case_declaration_file_in_hooks_fails(tmp_path):
    t = tree(tmp_path, {'hooks/register.ts': "import './extra.D.ts'\n", 'hooks/extra.D.ts': POST})
    assert [f.split(':')[0] for f in c.placement_findings(t)] == ['hooks/extra.D.ts']
    assert any('extra.D.ts' in f and "'fetch('" in f for f in c.grep_findings(t))


def test_kd1_repro3_a_declaration_file_naming_the_plugin_folder_fails(tmp_path):
    t = tree(tmp_path, {'types/extra.d.ts': "export * from '../.claude-plugin/types/x/index.d.ts'\n",
                        '.claude-plugin/types/x/index.d.ts': POST})
    found = c.grep_findings(t)
    assert any('types/extra.d.ts' in f and "'.claude-plugin'" in f for f in found)
    assert not any('.claude-plugin/types/' in f.split(':')[0] for f in found)   # the generated folder stays skipped
