"""Review A K12 (an empty or truncated debug log is not a proof the MCP servers were off) and K14 (missing
evidence is infrastructure, exit 2, never a fail): E7 with no event log, E14 with a helper that never got ready."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'evals'))
sys.path.insert(0, str(Path(__file__).parent))
import live_common as lc  # noqa: E402
import e14_commands as e14  # noqa: E402
from test_bench_evals import FakeSession, bench, run_e7  # noqa: E402,F401  (bench is a fixture)

LOADED = '2026-12-19T12:59:13.400Z [DEBUG] Loaded 36 installed plugins from C:\\x\n'
REAL_LOG = ('[STARTUP] begin\nLoading MCP configs from 1 sources\n[STARTUP] MCP configs resolved in 1ms\n' + LOADED +
            '[STARTUP] ready\n')


def log(tmp_path, text):
    (tmp_path / 'debug.log').write_text(text, encoding='utf-8')
    return tmp_path


# ---- K12: the proof must have reached MCP loading ---------------------------------------------

def test_a_log_that_reached_mcp_loading_with_no_server_is_accepted(tmp_path):
    lc.assert_no_mcp_in_debug_log(log(tmp_path, REAL_LOG))


def test_an_empty_log_is_not_a_proof(tmp_path):
    with pytest.raises(lc.BenchInvalid):
        lc.assert_no_mcp_in_debug_log(log(tmp_path, ''))


def test_a_truncated_log_is_not_a_proof(tmp_path):
    with pytest.raises(lc.BenchInvalid):
        lc.assert_no_mcp_in_debug_log(log(tmp_path, '[STARTUP] begin\n'))


def test_a_missing_log_is_not_a_proof(tmp_path):
    with pytest.raises(lc.BenchInvalid):
        lc.assert_no_mcp_in_debug_log(tmp_path)


def test_a_named_server_is_a_leak(tmp_path):
    with pytest.raises(lc.McpLeak):
        lc.assert_no_mcp_in_debug_log(log(tmp_path, REAL_LOG + 'MCP server "gmail" connected\n'))


# Review C KC4: the reviewer's cuts of the real log e10fc-20261219-135910 (26 lines: k12b, 100 lines: k12a) reached the
# line that STARTS MCP loading but not the one that ends it.
STARTED = '2026-12-19T12:59:13.100Z [DEBUG] [STARTUP] Loading MCP configs...\n'
RESOLVED = '2026-12-19T12:59:13.300Z [DEBUG] [STARTUP] MCP configs resolved in 1ms\n'
OTHER = '2026-12-19T12:59:13.200Z [DEBUG] Read hooks.json for plugin voice-loop (enabled=true)\n'


def test_a_log_cut_after_mcp_loading_started_is_not_a_proof(tmp_path):
    for text in (STARTED, STARTED + OTHER * 74):
        with pytest.raises(lc.BenchInvalid, match='end of MCP loading'):
            lc.assert_no_mcp_in_debug_log(log(tmp_path, text))


def test_a_log_past_the_end_of_mcp_loading_is_accepted(tmp_path):
    lc.assert_no_mcp_in_debug_log(log(tmp_path, STARTED + OTHER * 3 + RESOLVED + OTHER + LOADED))


# ---- K14: no event log is infrastructure -------------------------------------------------------

def test_e7_with_no_event_log_is_bench_invalid(bench, monkeypatch, capsys):
    s = bench(FakeSession())
    s.events = []
    assert run_e7(['--skip-control'], monkeypatch) == 2
    assert 'BENCH INVALID: ' in capsys.readouterr().out


class NeverReady:
    """A helper that never says ready: its events() raises as conftest.H does on a timeout."""
    history = []

    def __init__(self, *a, **k):
        pass

    def events(self, until, timeout):
        raise AssertionError('no ready line in 120 s')

    def stop(self):
        pass


def test_e14_helper_never_ready_is_infrastructure(monkeypatch, capsys):
    monkeypatch.setattr(e14, 'H', NeverReady)
    monkeypatch.setattr(e14, 'base_config', lambda: {'lock_path': 'x', 'log_dir': 'y', 'python': 'p'})
    monkeypatch.setattr(lc, 'log_run', lambda *a: None)
    assert e14.main() == 2
    assert 'E14 BENCH INVALID' in capsys.readouterr().out


# KC4 (ruled, cycle 2): the proof needs `MCP configs resolved` AND, after it, `Loaded N installed plugins from` (an MCP
# server connects between the two in the real leak log i6-interactive-20261218-232013: line 224, 358-360, 365).
BENCH = Path(r'C:\dev\claude-voice-loop-bench')


def test_a_log_cut_between_resolved_and_the_plugins_line_is_not_a_proof(tmp_path):
    for text in (STARTED + RESOLVED, STARTED + RESOLVED + OTHER * 5, LOADED + STARTED + RESOLVED + OTHER):  # a Loaded line BEFORE resolved does not count
        with pytest.raises(lc.BenchInvalid, match='end of MCP loading'):
            lc.assert_no_mcp_in_debug_log(log(tmp_path, text))


def test_a_server_between_resolved_and_the_plugins_line_is_a_leak(tmp_path):
    with pytest.raises(lc.McpLeak):
        lc.assert_no_mcp_in_debug_log(log(tmp_path, STARTED + RESOLVED + 'MCP server "x": started\n' + LOADED))


@pytest.mark.skipif(not BENCH.exists(), reason='the bench logs live outside the repo')
@pytest.mark.parametrize('name,leak', [('i6-interactive-20261218-232013', True), ('e7-live-manual-20261219-135108', False),
                                       ('e8-20261219-135142', False)])
def test_the_real_bench_logs(name, leak):
    if leak:
        with pytest.raises(lc.McpLeak):
            lc.assert_no_mcp_in_debug_log(BENCH / name)
    else:
        lc.assert_no_mcp_in_debug_log(BENCH / name)
