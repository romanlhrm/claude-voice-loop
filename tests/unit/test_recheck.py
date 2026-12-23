"""tools/recheck.ps1 (review A K5, S9, K17) on a stub harness: the real script copied into a throwaway repo whose
evals\\e7_permission.py and e8_dialog.py are stubs driven by environment variables. The only real process the script
starts besides the stubs is `claude --version`. No session, no helper."""
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

REAL = Path(__file__).resolve().parents[2] / 'tools' / 'recheck.ps1'
PWSH = shutil.which('pwsh')
pytestmark = pytest.mark.skipif(PWSH is None, reason='pwsh not installed')

STUB = '''
import os, sys
from pathlib import Path
name = Path(__file__).stem[:2].upper()
Path(__file__).parent.parent.joinpath(f'seen-{name}.txt').write_text(Path(__file__).parent.parent.joinpath('voice-loop.config.json').read_text(), encoding='utf-8')
# KC1: the config next to the plugin folder the stub was handed (live_common.ADDON's variable), and that folder.
plug = os.environ.get('VOICE_LOOP_PLUGIN_DIR')
Path(__file__).parent.parent.joinpath(f'plugin-{name}.txt').write_text(
    (plug + '\\n' + Path(plug).parent.joinpath('voice-loop.config.json').read_text()) if plug else 'none', encoding='utf-8')
if os.environ.get(f'{name}_BLOCK') == '1':  # stands for a run that is killed hard
    print('BASE=2.1.353', flush=True)
    Path(__file__).parent.parent.joinpath(f'started-{name}.txt').write_text('x', encoding='utf-8')
    import time; time.sleep(120)
if os.environ.get(f'{name}_NOBASE') != '1':
    print('BASE=' + os.environ.get(f'{name}_BASE', '2.1.353'))
print(name + ' stub')
sys.exit(int(os.environ.get(f'{name}_CODE', '0')))
'''


def harness(tmp_path, submit='false', config=None):
    (tmp_path / 'tools').mkdir()
    (tmp_path / 'evals').mkdir()
    shutil.copy(REAL, tmp_path / 'tools' / 'recheck.ps1')
    for f in ('e7_permission.py', 'e8_dialog.py'):
        (tmp_path / 'evals' / f).write_text(STUB, encoding='utf-8')
    (tmp_path / 'voice-loop.config.json').write_text(config or f'{{ "voice": "x",\n  "voice_submit": {submit}, "voice_stop": "off" }}', encoding='utf-8')
    (tmp_path / 'checked-version.txt').write_text('2.1.300', encoding='utf-8')
    (tmp_path / 'addon' / 'hooks').mkdir(parents=True)  # KC1: the add-on root recheck copies
    (tmp_path / 'addon' / 'hooks' / 'register.ts').write_text('// stub', encoding='utf-8')
    (tmp_path / 'phrases.json').write_text('{"send": ["send it"]}', encoding='utf-8')
    return tmp_path


def run(tmp_path, **env):
    done = subprocess.run([PWSH, '-NoProfile', '-File', str(tmp_path / 'tools' / 'recheck.ps1')], capture_output=True, text=True,
                          env={**os.environ, **env}, timeout=300, cwd=str(tmp_path))
    cfg = (tmp_path / 'voice-loop.config.json').read_text(encoding='utf-8')
    return done.returncode, done.stdout + done.stderr, (tmp_path / 'checked-version.txt').read_text(encoding='utf-8'), re.search(r'"voice_submit":\s*(\w+)', cfg).group(1)


def seen(tmp_path, who):
    return re.search(r'"voice_submit":\s*(\w+)', (tmp_path / f'seen-{who}.txt').read_text(encoding='utf-8')).group(1)


def seen_plugin(tmp_path, who):
    """(plugin folder, voice_submit in the config next to it) as the stub saw them."""
    plug, cfg = (tmp_path / f'plugin-{who}.txt').read_text(encoding='utf-8').split('\n', 1)
    return Path(plug), re.search(r'"voice_submit":\s*(\w+)', cfg).group(1)


def test_both_pass_runs_see_true_in_the_temporary_root_and_false_in_the_repo_config(tmp_path):
    code, out, checked, submit = run(harness(tmp_path, 'false'))
    assert (code, checked, submit) == (0, '2.1.353', 'false')
    assert seen(tmp_path, 'E7') == seen(tmp_path, 'E8') == 'false'  # KC1: the repo config is never written true
    assert seen_plugin(tmp_path, 'E7')[1] == seen_plugin(tmp_path, 'E8')[1] == 'true'
    assert 'RECHECK PASS' in out and 'controller may now set voice_submit true' in out


def test_both_pass_with_the_value_found_true_restores_true(tmp_path):
    code, out, checked, submit = run(harness(tmp_path, 'true'))
    assert (code, checked, submit) == (0, '2.1.353', 'true')


@pytest.mark.parametrize('env,why', [
    ({'E8_CODE': '1'}, 'E8 (exit 1)'),
    ({'E8_CODE': '2'}, 'E8 (exit 2)'),
    ({'E7_CODE': '2'}, 'E7 (exit 2)'),
    ({'E7_CODE': '1'}, 'E7 (exit 1)'),
    ({'E7_NOBASE': '1'}, 'E7 printed no BASE line'),
    ({'E8_NOBASE': '1'}, 'E8 printed no BASE line'),
    ({'E7_BASE': 'None'}, 'no base version in the event log'),
    ({'E7_BASE': '2.1.353', 'E8_BASE': '2.1.354'}, 'changed between the two runs'),
])
@pytest.mark.parametrize('found', ['false', 'true'])
def test_every_failure_fails_closed_with_its_reason(tmp_path, env, why, found):
    code, out, checked, submit = run(harness(tmp_path, found), **env)
    assert (code, checked, submit) == (1, '', 'false')
    assert why in out


def test_an_e7_failure_does_not_run_e8(tmp_path):
    run(harness(tmp_path), E7_CODE='1')
    assert not (tmp_path / 'seen-E8.txt').exists()


def test_the_stubs_see_true_in_the_temporary_root_and_false_in_the_repo_config_even_when_they_fail(tmp_path):
    run(harness(tmp_path, 'false'), E8_CODE='1')
    assert seen_plugin(tmp_path, 'E7')[1] == seen_plugin(tmp_path, 'E8')[1] == 'true'  # KC1: in the temporary root
    assert seen(tmp_path, 'E7') == seen(tmp_path, 'E8') == 'false'


def test_a_config_with_two_voice_submit_entries_is_refused_untouched(tmp_path):
    cfg = '{ "voice_submit": false, "x": { "voice_submit": false } }'
    code, out, checked, submit = run(harness(tmp_path, config=cfg))
    assert code == 2 and 'RECHECK REFUSED' in out and checked == '2.1.300'
    assert (tmp_path / 'voice-loop.config.json').read_text(encoding='utf-8') == cfg
    assert not (tmp_path / 'seen-E7.txt').exists()


# ---- review C KC1: the repo config is never written true; E7/E8 get a temporary add-on root -------------------

def test_the_plugin_folder_is_a_temporary_copy_removed_afterwards(tmp_path):
    run(harness(tmp_path, 'false'))
    plug, _ = seen_plugin(tmp_path, 'E7')
    assert plug.name == 'addon' and not plug.is_relative_to(tmp_path) and plug == seen_plugin(tmp_path, 'E8')[0]
    assert not plug.parent.exists()


def test_a_missing_addon_folder_fails_closed(tmp_path):
    h = harness(tmp_path, 'true')
    shutil.rmtree(h / 'addon')
    code, out, checked, submit = run(h)
    assert (code, checked, submit) == (1, '', 'false') and 'error' in out
    assert not (h / 'seen-E7.txt').exists()


@pytest.mark.parametrize('who', ['E7', 'E8'])
@pytest.mark.parametrize('found', ['false', 'true'])
def test_a_hard_kill_during_e7_or_e8_leaves_the_repo_config_untouched(tmp_path, who, found):
    """The reviewer's recheck_kill.py as a test: the process tree is ended with taskkill /T /F (no finally runs)."""
    h = harness(tmp_path, found)
    before = (h / 'voice-loop.config.json').read_bytes()
    p = subprocess.Popen([PWSH, '-NoProfile', '-File', str(h / 'tools' / 'recheck.ps1')], cwd=str(h),
                         env={**os.environ, f'{who}_BLOCK': '1'}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t0 = time.time()
    while not (h / f'started-{who}.txt').exists() and time.time() - t0 < 60:
        time.sleep(0.2)
    subprocess.run(['taskkill', '/PID', str(p.pid), '/T', '/F'], capture_output=True)
    p.wait(10)
    assert (h / f'started-{who}.txt').exists()  # the kill landed inside the run, not before it
    plug, submit = seen_plugin(h, who)
    shutil.rmtree(plug.parent, ignore_errors=True)  # what a hard kill leaves: the temporary folder only
    assert submit == 'true'
    assert (h / 'voice-loop.config.json').read_bytes() == before
    assert (h / 'checked-version.txt').read_text(encoding='utf-8') == '2.1.300'


def test_the_live_checks_take_the_plugin_folder_from_one_variable(monkeypatch, tmp_path):
    """KC1: E7's, E8's and the dictation checks' preflight, and the session live_session.ps1 starts, all use
    live_common.ADDON, which VOICE_LOOP_PLUGIN_DIR sets."""
    import sys
    sys.path.insert(0, str(REAL.parents[1] / 'evals'))
    import live_common as lc
    import e7_permission as e7
    import e8_dialog as e8
    import dictation_common as dc
    env = {**os.environ, 'VOICE_LOOP_PLUGIN_DIR': str(tmp_path / 'addon')}
    got = subprocess.run([sys.executable, '-c', 'import live_common as lc; print(lc.ADDON)'], cwd=str(REAL.parents[1] / 'evals'),
                         env=env, capture_output=True, text=True).stdout.strip()
    assert Path(got) == tmp_path / 'addon'
    other = tmp_path / 'other' / 'addon'
    monkeypatch.setattr(lc, 'ADDON', other)
    seen = []
    monkeypatch.setattr(lc, 'batch_preflight', lambda name, model, extra, env: seen.append(list(extra)) or False)
    monkeypatch.setattr(sys, 'argv', ['e7_permission.py'])
    assert e7.main() == 2 and e8.main() == 2 and dc.run_session('e1', [], None, None, '') == 2
    assert seen == [['--plugin-dir', str(other)]] * 3

    def capture(args, **k):
        raise RuntimeError(args[-1])
    monkeypatch.setattr(lc.subprocess, 'run', capture)
    with pytest.raises(RuntimeError) as e:
        lc.start_session('manual', tmp_path)
    assert f"-PluginDir '{other}'" in str(e.value)


def test_live_session_takes_the_plugin_folder_it_is_given():
    ps1 = (REAL.parent / 'live_session.ps1').read_text(encoding='utf-8')
    assert "@('--plugin-dir', ('\"' + $PluginDir + '\"'))" in ps1 and "Join-Path $Repo 'addon') + '\"'" not in ps1
