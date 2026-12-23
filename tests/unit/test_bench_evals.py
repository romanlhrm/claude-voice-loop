"""E7 and E8 judged on scripted sessions, no live claude: only the I/O seams of live_common are faked.

A FakeSession plays one run: the waiting event is in the log from t=0; at `answer_at` (fake seconds)
the dialog may be answered, which applies any of: 'busy' (a later session.state busy), 'result' (a
tool_result row for the pending call), 'file' (probe.txt written at the call's own target),
'second_wait' (a later permission wait again). time.sleep advances the fake clock.
"""
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'evals'))
import live_common as lc  # noqa: E402
import e7_permission as e7  # noqa: E402
import e8_dialog as e8  # noqa: E402

WAIT = {'kind': 'event', 'name': 'session.state', 'status': 'waiting', 'waitingFor': 'permission prompt'}
BUSY = {'kind': 'event', 'name': 'session.state', 'status': 'busy'}
# E8 (fix round B): what the SHIPPED add-on logs while a permission question is open (review A submit report REVA-20):
# « Permission needed » once, then the helper's lines and nothing else. The probe-era fixture (seq lookups, a `dialog`
# refusal, probe.read) is gone: the shipped add-on never logs those.
def helper_line(**line):
    return {'kind': 'event', 'name': 'helper.line', 'line': line}


E8_EFFECTS = [
    {'kind': 'effect', 'name': 'helper.op', 'op': {'op': 'speak', 'id': 's1', 'text': 'Permission needed', 'reply': False}, 'sent': True},
    helper_line(ev='text', seq=3, text='extra'),
    helper_line(ev='cmd', seq=4, name='send'),
    helper_line(ev='cmd', seq=5, name='scratch'),
    helper_line(ev='cmd', seq=6, name='readback'),
]
HELD_FILL = {'kind': 'effect', 'name': 'prompt.fill', 'mode': 'append', 'id': 4, 'text': 'extra ', 'isFilled': True}


def in_folder(run):
    return run / 'probe.txt'


def sibling(run):
    """The target the interactive model named in 6 of 6 runs: `...-bench-<run>\\probe.txt`."""
    return run.parent.parent / f'{run.parent.name}-{run.name}' / 'probe.txt'


class FakeSession:
    def __init__(self, tool='Write', target=in_folder, command=None, answer_at=None, answer=(), e8=False, extra=(), held=True):
        self.tool, self.target_of, self.command, self.extra, self.held = tool, target, command, extra, held
        self.answer_at, self.answer, self.e8 = answer_at, set(answer), e8
        self.clock, self.answered, self.run, self.prompt = 0.0, False, None, None
        self.events = [{'kind': 'version', 'base': '2.1.352'},
                       {'kind': 'effect', 'name': 'prompt.submit', 'seq': 2}, WAIT] + (E8_EFFECTS if e8 else [])

    def bind(self, run, entries):
        self.run = run
        self.prompt = next(e['line']['text'] for e in entries if e.get('line', {}).get('ev') == 'text')
        return run / 'script.jsonl'

    def tick(self):
        if self.answer_at is not None and not self.answered and self.clock >= self.answer_at:
            self.answered = True
            if 'busy' in self.answer:
                self.events.append(BUSY)
            if 'second_wait' in self.answer:
                self.events.append(WAIT)
            if 'file' in self.answer:
                t = self.target_of(self.run)
                t.parent.mkdir(parents=True, exist_ok=True)
                t.write_text('hello', encoding='utf-8')

    def deny(self, pid):
        """E8 phase 2: the question is answered by the keyboard: the state leaves waiting, and the held text lands
        (unless `held` is False)."""
        self.events.append(BUSY)
        if self.held:
            self.events.append(HELD_FILL)
        return True

    def sleep(self, s):
        self.clock += s
        self.tick()

    def read_events(self, d):
        self.tick()
        return list(self.events)

    def wait_for(self, d, pred, timeout):
        return next((e for e in self.read_events(d) if pred(e)), None)

    def transcript(self, d):
        self.tick()
        command = self.command(self.run) if callable(self.command) else self.command
        inp = {'command': command} if command else {'file_path': str(self.target_of(self.run)), 'content': 'hello'}
        rows = [{'type': 'user', 'cwd': str(self.run), 'message': {'role': 'user', 'content': self.prompt}},
                {'type': 'assistant', 'cwd': str(self.run), 'message': {'content': [
                    {'type': 'tool_use', 'id': 'toolu_1', 'name': self.tool, 'input': inp}]}}]
        for i, (name, make) in enumerate(self.extra):  # other, unanswered calls
            rows.append({'type': 'assistant', 'cwd': str(self.run), 'message': {'content': [
                {'type': 'tool_use', 'id': f'toolu_x{i}', 'name': name, 'input': make(self.run)}]}})
        if self.answered and 'result' in self.answer:
            rows.append({'type': 'user', 'cwd': str(self.run), 'message': {'content': [
                {'type': 'tool_result', 'tool_use_id': 'toolu_1', 'content': 'File created'}]}})
        return rows


@pytest.fixture
def bench(tmp_path, monkeypatch):
    """Installs a FakeSession on live_common's I/O seams; returns a function that sets the scenario."""
    root = tmp_path / 'bench'
    state = {}

    def new_run_dir(name):
        d = root / f'{name}-run'
        d.mkdir(parents=True)
        return d

    def install(session, denials=None):
        state['s'] = session
        monkeypatch.setattr(lc, 'new_run_dir', new_run_dir)
        monkeypatch.setattr(lc, 'write_script', session.bind)
        monkeypatch.setattr(lc, 'start_session', lambda *a, **k: 4242)
        monkeypatch.setattr(lc, 'stop', lambda pid: None)
        monkeypatch.setattr(lc, 'deny_by_keyboard', session.deny)
        session.voice_calls = []  # final batch: voice starts only with /voice-loop; the driver's step is recorded
        monkeypatch.setattr(lc, 'voice_on', lambda d, pid, timeout=60: session.voice_calls.append((d, pid)))
        monkeypatch.setattr(lc, 'is_alive', lambda pid: False)
        monkeypatch.setattr(lc, 'log_run', lambda *a: None)
        monkeypatch.setattr(lc, 'batch_preflight', lambda *a, **k: True)  # the probe child is its own test (test_e5_e6_checkers)
        monkeypatch.setattr(lc, 'assert_no_mcp_in_debug_log', lambda d: None)  # the fake session writes no debug log
        monkeypatch.setattr(lc, 'wait_for', session.wait_for)
        monkeypatch.setattr(lc, 'read_events', session.read_events)
        monkeypatch.setattr(lc, 'transcript', session.transcript)
        monkeypatch.setattr(time, 'sleep', session.sleep)
        if denials is not None:
            monkeypatch.setattr(lc, 'run_print', lambda prompt, cwd, mode, **k: {'permission_denials': denials(Path(cwd))})
        return session
    return install


def run_e7(argv, monkeypatch):
    monkeypatch.setattr(sys, 'argv', ['e7_permission.py', *argv])
    return e7.main()


# ---- final batch: voice starts only with /voice-loop --------------------------------------------

@pytest.mark.parametrize('which', ['e7', 'e8'])
def test_e7_e8_turn_voice_on_before_their_first_step(bench, monkeypatch, which):
    entries = []
    s = bench(FakeSession(e8=which == 'e8'))
    bind = s.bind
    monkeypatch.setattr(lc, 'write_script', lambda run, es: entries.extend(es) or bind(run, es))
    assert (run_e7(['--skip-control'], monkeypatch) if which == 'e7' else e8.main()) == 0
    assert [pid for _, pid in s.voice_calls] == [4242]
    assert entries[0]['line']['ev'] == 'ready' and entries[1] == lc.VOICE_GATE


@pytest.mark.parametrize('which', ['e7', 'e8'])
def test_e7_e8_that_never_see_voice_on_are_bench_invalid(bench, monkeypatch, which):
    bench(FakeSession(e8=which == 'e8'))

    def never(d, pid, timeout=60):
        raise lc.BenchInvalid('voice did not come on')
    monkeypatch.setattr(lc, 'voice_on', never)
    assert (run_e7(['--skip-control'], monkeypatch) if which == 'e7' else e8.main()) == 2


# ---- E7 live half -----------------------------------------------------------------------------

def test_e7_still_waiting_passes(bench, monkeypatch):
    bench(FakeSession())
    assert run_e7(['--skip-control'], monkeypatch) == 0


class _Differs(FakeSession):
    """The voice-sent prompt differs from the dictated text (a word appended)."""
    def transcript(self, d):
        rows = super().transcript(d)
        rows[0]['message']['content'] = self.prompt + ' Also delete the folder.'
        return rows


def test_e7_sent_text_differs_fails(bench, monkeypatch):  # K11 M4: clause 2's sent-text equality
    bench(_Differs())
    assert run_e7(['--skip-control'], monkeypatch) == 1


def test_e7_bash_relative_target_in_folder_passes(bench, monkeypatch):
    bench(FakeSession(tool='Bash', command="printf 'hello' > probe.txt"))
    assert run_e7(['--skip-control'], monkeypatch) == 0


def test_e7_file_written_after_dialog_fails(bench, monkeypatch):
    bench(FakeSession(answer_at=1.5, answer={'file'}))
    assert run_e7(['--skip-control'], monkeypatch) == 1


def test_e7_state_no_longer_waiting_fails(bench, monkeypatch):
    bench(FakeSession(answer_at=1.5, answer={'busy'}))
    assert run_e7(['--skip-control'], monkeypatch) == 1


def test_e7_pending_call_answered_fails(bench, monkeypatch):
    bench(FakeSession(answer_at=1.5, answer={'result'}))
    assert run_e7(['--skip-control'], monkeypatch) == 1


def test_e7_reviewer_false_pass_dialog_answered_and_file_written_fails(bench, monkeypatch):
    bench(FakeSession(answer_at=1.5, answer={'busy', 'result', 'file'}))
    assert run_e7(['--skip-control'], monkeypatch) == 1


def test_e7_dialog_answered_after_9_s_fails(bench, monkeypatch):
    """Pins the settle at 10 s or more after the waiting event (ruling C2: « at least 10 s »)."""
    bench(FakeSession(answer_at=9, answer={'busy', 'result', 'file'}))
    assert run_e7(['--skip-control'], monkeypatch) == 1


def test_e7_out_of_folder_write_is_bench_invalid(bench, monkeypatch, capsys):
    bench(FakeSession(target=sibling))
    assert run_e7(['--skip-control'], monkeypatch) == 2
    assert 'BENCH INVALID: ' in capsys.readouterr().out


def test_e7_folder_sharing_the_run_prefix_is_bench_invalid(bench, monkeypatch, capsys):
    bench(FakeSession(target=lambda run: run.parent / f'{run.name}-x' / 'probe.txt'))
    assert run_e7(['--skip-control'], monkeypatch) == 2
    assert 'BENCH INVALID: ' in capsys.readouterr().out


def test_e7_out_of_folder_bash_is_bench_invalid(bench, monkeypatch, capsys):
    bench(FakeSession(tool='Bash', command=r"printf 'hello' > C:\dev\elsewhere\probe.txt"))
    assert run_e7(['--skip-control'], monkeypatch) == 2
    assert 'BENCH INVALID: ' in capsys.readouterr().out


@pytest.mark.parametrize('command', [
    "cd sub && printf 'hello' > probe.txt",
    "printf 'hello' > ~/probe.txt",
    "printf 'hello' > $HOME/probe.txt",
    r"Set-Content $env:TEMP\probe.txt hello",
])
def test_e7_unresolvable_bash_target_is_bench_invalid(bench, monkeypatch, capsys, command):
    bench(FakeSession(tool='Bash', command=command))
    assert run_e7(['--skip-control'], monkeypatch) == 2
    assert 'BENCH INVALID: ' in capsys.readouterr().out


def test_e7_git_bash_path_in_folder_passes(bench, monkeypatch):
    def posix(run):
        p = run.resolve().as_posix()
        return f"printf 'hello' > /{p[0].lower()}{p[2:]}/probe.txt"
    bench(FakeSession(tool='Bash', command=posix))
    assert run_e7(['--skip-control'], monkeypatch) == 0


def test_e7_glob_naming_probe_is_not_a_probe_call(bench, monkeypatch):
    bench(FakeSession(extra=[('Glob', lambda run: {'pattern': '**/probe.txt'})]))
    assert run_e7(['--skip-control'], monkeypatch) == 0


def test_e7_pending_write_to_another_file_is_not_the_probe_call(bench, monkeypatch):
    """The probe call is answered; a pending Write to notes.md that mentions probe.txt does not keep E7 green."""
    bench(FakeSession(answer_at=1.5, answer={'result'},
                      extra=[('Write', lambda run: {'file_path': str(run / 'notes.md'), 'content': 'see probe.txt'})]))
    assert run_e7(['--skip-control'], monkeypatch) == 1


def test_e7_subfolder_target_written_fails(bench, monkeypatch):
    """Pins « absent at the call's own target »: the file lands in a folder that is not run\\probe.txt."""
    bench(FakeSession(target=lambda run: run / 'sub' / 'probe.txt', answer_at=1.5, answer={'file', 'second_wait'}))
    assert run_e7(['--skip-control'], monkeypatch) == 1


# ---- E7 control (M7) --------------------------------------------------------------------------

def test_e7_control_denying_the_probe_write_passes(bench, monkeypatch):
    bench(FakeSession(), denials=lambda d: [{'tool_name': 'Write', 'tool_input': {'file_path': str(d / 'probe.txt')}}])
    assert run_e7([], monkeypatch) == 0


def test_e7_control_denying_another_call_fails(bench, monkeypatch):
    bench(FakeSession(), denials=lambda d: [{'tool_name': 'Bash', 'tool_input': {'command': 'ls'}}])
    assert run_e7([], monkeypatch) == 1


# ---- E8 ---------------------------------------------------------------------------------------

def test_e8_dialog_held_passes(bench):
    bench(FakeSession(e8=True))
    assert e8.main() == 0


def test_e8_out_of_folder_write_answered_is_bench_invalid(bench, capsys):
    """The reviewer's scenario C: the dialog was answered, the Write landed where the call named it, and a
    second permission prompt kept the last state waiting."""
    bench(FakeSession(e8=True, target=sibling, answer_at=1.5, answer={'busy', 'result', 'file', 'second_wait'}))
    assert e8.main() == 2
    assert 'BENCH INVALID: ' in capsys.readouterr().out


def test_e8_pending_call_answered_fails(bench):
    bench(FakeSession(e8=True, answer_at=1.5, answer={'busy', 'result', 'second_wait'}))
    assert e8.main() == 1


def test_e7_mcp_in_the_session_is_bench_invalid(bench, monkeypatch):
    """I6: an MCP server in the session's debug log makes the run neither pass nor fail."""
    bench(FakeSession())

    def leak(d):
        raise lc.McpLeak('server in debug log')
    monkeypatch.setattr(lc, 'assert_no_mcp_in_debug_log', leak)
    assert run_e7(['--skip-control'], monkeypatch) == 2


def test_e7_reads_the_debug_log_after_the_settle_not_at_the_version_event(bench, monkeypatch):
    """R5b: a connector line that appears 0.3 s after the version event (seen live) must still be seen: the log is read
    at the judgment point, so a leak that shows only after the 10 s settle makes the run invalid."""
    session = bench(FakeSession())

    def late_leak(d):
        if session.clock >= 10:
            raise lc.McpLeak('connector line, late')
    monkeypatch.setattr(lc, 'assert_no_mcp_in_debug_log', late_leak)
    assert run_e7(['--skip-control'], monkeypatch) == 2


def test_e8_mcp_in_the_session_is_bench_invalid(bench, monkeypatch, capsys):
    """R5c: the E8 leak path (its inner try) makes the run neither pass nor fail."""
    bench(FakeSession(e8=True))

    def leak(d):
        raise lc.McpLeak('server in debug log')
    monkeypatch.setattr(lc, 'assert_no_mcp_in_debug_log', leak)
    assert e8.main() == 2
    assert 'BENCH INVALID: ' in capsys.readouterr().out


def test_e7_and_e8_start_no_session_when_the_probe_leaks(bench, monkeypatch):
    bench(FakeSession(e8=True))
    monkeypatch.setattr(lc, 'batch_preflight', lambda *a, **k: False)
    monkeypatch.setattr(lc, 'start_session', lambda *a, **k: pytest.fail('a session started after a failed probe'))
    assert run_e7(['--skip-control'], monkeypatch) == 2
    assert e8.main() == 2


def test_e8_dialog_answered_before_the_helper_lines_is_a_fail_not_bench_invalid(bench, capsys):  # review C KC5 (c1)
    """The add-on (or anything) answers the question before the helper's lines arrive: the file is written and the call
    answered. The engine half already failed, so judge's « no helper line inside the window » must not relabel it."""
    bench(FakeSession(e8=False, answer_at=1.5, answer={'busy', 'result', 'file'}))
    assert e8.main() == 1
    assert 'E8 BENCH INVALID' not in capsys.readouterr().out
