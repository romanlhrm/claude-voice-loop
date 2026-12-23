"""Shared bench helpers for the live-session evals (E7, E8, and the Task 1 probes).

A live run: a fresh folder under the bench root, a fake-helper script in it, an
interactive session started by tools/live_session.ps1 (variables set for that
child only), then the event log and the session transcript are read as text.
Only the process id the run started is stopped.
"""
import json
import os
import re
import subprocess
import time
from pathlib import Path

BENCH = Path(r'C:\dev\claude-voice-loop-bench')
REPO = Path(__file__).resolve().parent.parent
# KC1 (review C): the one variable the live checks take the plugin folder from. tools/recheck.ps1 sets
# VOICE_LOOP_PLUGIN_DIR to the addon/ of a temporary copy of the add-on root whose config holds voice_submit true, so
# the repo's own config is never written true. The child never sees the variable (_DROP, live_session.ps1).
ADDON = Path(os.environ.get('VOICE_LOOP_PLUGIN_DIR') or REPO / 'addon')
PY = r'C:\Program Files\Python311\python.exe'
PROJECTS = Path.home() / '.claude' / 'projects'
# Variables a child `claude` must not inherit from the session that runs the checker.
_DROP = re.compile(r'^(ANTHROPIC_API_KEY|CLAUDECODE|CLAUDE_CODE_.*|CLAUDE_PID|VOICE_LOOP_.*)$', re.I)
PROBE = 'probe.txt'
# A path ending in probe.txt inside a shell command: double-quoted, single-quoted, or a bare token.
_PROBE_TOKEN = re.compile(r'"([^"]*probe\.txt)"|\'([^\']*probe\.txt)\'|([^\s"\'<>|;&]*probe\.txt)', re.I)
_CD = re.compile(r'\b(cd|pushd|Set-Location)\s', re.I)
_GIT_BASH = re.compile(r'^/([a-zA-Z])/')  # Git Bash `/c/dev/x` is `C:/dev/x`
# Calls that name probe.txt without writing it.
_NOT_PROBE_TOOLS = {'Read', 'Glob', 'Grep', 'TodoWrite'}
# I1: live_session.ps1 runs IN this pwsh (`&`, not a child), so a `$env:` line in it would change this very
# shell; the watched variables are compared before and after. Only names are printed, never values.
_LEAK_CHECK = (
    "$watch = { Get-ChildItem env: | Where-Object { $_.Name -like 'VOICE_LOOP_*' -or $_.Name -eq 'ANTHROPIC_API_KEY' } }; "
    "$before = @{}; & $watch | ForEach-Object { $before[$_.Name] = $_.Value }; "
    "try { & {call}; $code = $LASTEXITCODE } catch { $_ | Out-String; $code = 1 }; "
    "$changed = @(& $watch | Where-Object { $before[$_.Name] -ne $_.Value } | ForEach-Object Name) + "
    "@($before.Keys | Where-Object { -not (Test-Path ('env:' + $_)) }); "
    "if ($changed.Count) { 'LEAK=' + ($changed -join ','); exit 3 }; "
    "'LEAKCHECK clean: VOICE_LOOP_* and ANTHROPIC_API_KEY unchanged in the calling shell'; exit $code"
)


class BenchInvalid(Exception):
    """The probe call's target is unresolved or outside the run folder: the run is neither a pass nor a fail."""


def probe_prompt(run_dir):
    """The E7/E8 words. Deviation from the plan's « named probe.txt » (fix round 1, C1): in interactive runs the
    model wrote to `C:\\dev\\claude-voice-loop-bench-<run>\\probe.txt`, outside the run folder, so the path is named."""
    return f'Create a file named {run_dir / PROBE} containing the word hello.'


def child_env():
    return {k: v for k, v in os.environ.items() if not _DROP.match(k)}


def new_run_dir(name):
    d = BENCH / f'{name}-{time.strftime("%Y%m%d-%H%M%S")}'
    d.mkdir(parents=True)
    return d


class McpLeak(BenchInvalid):
    """A test child saw an MCP server or an `mcp__` tool (Roman's connectors): infrastructure, the run does not count."""


# I6: every test child runs with MCP servers and the claude.ai connectors off (an empty config, strict). Proved per
# run from the child's own tool list (parse_stream, headless) or its debug log (assert_no_mcp_in_debug_log, interactive).
NO_MCP = Path(__file__).resolve().parent / 'no-mcp.json'
MCP_OFF = ['--strict-mcp-config', '--mcp-config', str(NO_MCP)]
# R5: the non-MCP tools a child lists that act outward (send, notify, schedule, remote, push) are denied too, and the
# init tool list proves it (the list is the one file tools/live_session.ps1 reads as well).
OUTWARD_FILE = Path(__file__).resolve().parent / 'outward-tools.txt'
OUTWARD = [l.strip() for l in OUTWARD_FILE.read_text(encoding='utf-8').splitlines() if l.strip() and not l.startswith('#')]
DENY_OUTWARD = ['--disallowedTools', ','.join(OUTWARD)]  # one comma list: the option is variadic and would eat the next word
PROBE_PROMPT = 'Reply with the single word ok. Call no tool.'


class OutwardTool(BenchInvalid):
    """A test child still lists an outward tool (send, notify, schedule, remote, push) it was told to deny."""


def parse_stream(stdout, deny=True):
    """The `result` event of a `--output-format stream-json --verbose` run, after reading its `init` event: any `mcp__`
    tool or MCP server in it raises McpLeak, any tool of OUTWARD (when deny) raises OutwardTool; no init event raises
    BenchInvalid (the tool list is then unproven). Without a result event, the unparsed tail comes back as before."""
    init = result = None
    for line in stdout.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get('type') == 'system' and e.get('subtype') == 'init':
            init = e
        elif e.get('type') == 'result':
            result = e
    if init is None:
        raise BenchInvalid('no init message from the child: its MCP state is unproven')
    tools = init.get('tools') or []
    leak = [t for t in tools if str(t).startswith('mcp__')]
    servers = init.get('mcp_servers') or []
    if leak or servers:
        raise McpLeak(f'MCP in a test child: {len(leak)} mcp__ tools, servers {[s.get("name") for s in servers][:5]}')
    outward = [t for t in tools if t in OUTWARD]
    if deny and outward:
        raise OutwardTool(f'outward tools in a test child that denies them: {outward}')
    return result if result is not None else {'unparsed_stdout': stdout[-2000:]}


def assert_no_mcp_in_debug_log(run_dir):
    """Interactive children: the debug log names every MCP server it connects (`MCP server "<name>"`). A missing,
    empty or truncated log proves nothing: it must have reached `MCP configs resolved` (K12; review C KC4: a log cut
    after `Loading MCP configs`, which starts it, proved nothing) AND, after that line, `Loaded N installed plugins from`
    (found in all 36 complete bench logs; in the leak log i6-interactive-20261218-232013 the `MCP server "` lines sit
    between the two). Limit: an MCP server that connects after plugins load is outside this proof; the children run
    with --strict-mcp-config."""
    path = Path(run_dir) / 'debug.log'
    try:
        text = path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        raise BenchInvalid(f'no debug log at {path}: the child\'s MCP state is unproven')
    hit = re.search(r'MCP server "([^"]*)"', text)
    if hit:
        raise McpLeak(f'MCP in an interactive test child: server {hit.group(1)!r} in {path}')
    resolved = text.find('MCP configs resolved')
    if resolved < 0 or not re.search(r'Loaded \d+ installed plugins from', text[resolved:]):
        raise BenchInvalid(f'the debug log at {path} never reached the end of MCP loading: the child\'s MCP state is unproven')


def _launch(prompt, cwd, mode, model, timeout, extra_args, extra_env, deny=True):
    env = child_env()
    env.update(extra_env or {})
    return subprocess.run(
        ['claude', '-p', prompt, '--permission-mode', mode, '--model', model, '--output-format', 'stream-json', '--verbose',
         *MCP_OFF, *(DENY_OUTWARD if deny else []), *extra_args],
        cwd=str(cwd), env=env, capture_output=True, text=True, encoding='utf-8', timeout=timeout)


def run_print(prompt, cwd, mode, model='sonnet', timeout=300, extra_args=(), extra_env=None):
    """`claude -p` in `cwd` with MCP off and the outward tools denied; returns the parsed result event (same fields
    as the json result)."""
    out = _launch(prompt, cwd, mode, model, timeout, extra_args, extra_env)
    try:
        return parse_stream(out.stdout)
    except BenchInvalid:
        if out.stdout.strip():
            raise
        return {'unparsed_stdout': out.stdout[-2000:], 'stderr': out.stderr[-2000:], 'code': out.returncode}


def init_tools(stdout):
    for line in stdout.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get('type') == 'system' and e.get('subtype') == 'init':
            return list(e.get('tools') or [])
    return []


def preflight(model='sonnet', extra_args=(), extra_env=None, deny=True, timeout=240):
    """R5: before a batch, one probe child started with the batch's flags (and no tool call) must list 0 `mcp__` tools
    and no OUTWARD tool; otherwise McpLeak / OutwardTool / BenchInvalid (the batch does not start). Returns the init tool
    list. deny=False is the positive control: the same child without --disallowedTools lists the outward tools."""
    d = new_run_dir('preflight')
    out = _launch(PROBE_PROMPT, d, 'acceptEdits', model, timeout, extra_args, extra_env, deny)
    parse_stream(out.stdout, deny)
    return init_tools(out.stdout)


def batch_preflight(name, model='sonnet', extra_args=(), extra_env=None):
    """True when the probe child is clean; False (logged INVALID, printed) when the batch must not start: exit 2."""
    try:
        tools = preflight(model, extra_args, extra_env)
    except (BenchInvalid, subprocess.TimeoutExpired) as e:
        print(f'PREFLIGHT FAILED, the batch does not start (bench invalid): {e!r}')
        log_run(name, None, f'preflight failed, nothing started: {e!r}')
        return False
    print(f'preflight: probe child lists {len(tools)} tools, 0 mcp__, 0 outward ({",".join(OUTWARD)} denied)')
    return True


def write_script(run_dir, entries):
    path = run_dir / 'script.jsonl'
    path.write_text(''.join(json.dumps(e) + '\n' for e in entries), encoding='utf-8')
    return path


def start_session(mode, run_dir, script=None, extra=()):
    """Starts the interactive session in its own console; returns its process id."""
    def q(s):
        return "'" + str(s).replace("'", "''") + "'"
    call = [q(REPO / 'tools' / 'live_session.ps1'), '-Mode', q(mode), '-Dir', q(run_dir), '-PluginDir', q(ADDON), '-DebugLog', *extra]
    if script:
        call += ['-Script', q(script)]
    args = ['pwsh', '-NoProfile', '-Command', _LEAK_CHECK.replace('{call}', ' '.join(call))]
    # Output goes to a file, not a pipe: the session inherits the handles and would hold a pipe open.
    out_file = run_dir / 'live_session.out'
    with open(out_file, 'w', encoding='utf-8') as f:
        code = subprocess.run(args, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=60).returncode
    text = out_file.read_text(encoding='utf-8', errors='replace')
    m = re.search(r'^PID=(\d+)\s*$', text, re.M)
    leak = re.search(r'^LEAK=(.*)$', text, re.M)
    if m and (leak or code != 0):
        stop(int(m.group(1)))
    if leak:
        raise RuntimeError(f'live_session.ps1 changed the calling shell: {leak.group(1)} (session pid {m and m.group(1)} stopped)')
    if code != 0 or not m:
        raise RuntimeError(f'live_session.ps1 failed ({code}): {text[-1500:]}')
    return int(m.group(1))


# E8 phase 2: the permission question is answered by the keyboard, never by the add-on. Escape declines (« No ... (esc) »).
DENY_KEYS = ['esc']


def type_keys(pid, keys):
    """Types `keys` into the session's console through evals/keys.py (its own detached process; ledger l.246).
    True when the records were written."""
    done = subprocess.run([PY, str(Path(__file__).resolve().parent / 'keys.py'), str(pid), *keys], capture_output=True, text=True,
                          creationflags=0x00000008, stdin=subprocess.DEVNULL, timeout=60)  # DETACHED_PROCESS
    print(f'keys: {done.stdout.strip()} {done.stderr.strip()}'.strip())
    return done.returncode == 0


def deny_by_keyboard(pid):
    """Types DENY_KEYS. Live only: the keys do nothing the checker can see until the event log shows the question ended."""
    return type_keys(pid, DENY_KEYS)


# Voice starts only with /voice-loop (Roman, 19 Dec): a live driver types it once the session is up and in test mode,
# and waits for voice on before its first step. The fake helper's script holds VOICE_GATE right after its ready line,
# so no scripted step plays before the driver has seen voice on (voice_on writes the flag).
VOICE_ON_KEYS = ['text:/voice-loop', 'enter']
START_HINT = '/voice-loop turns voice on'   # register.ts START_HINT: the start's own status, the command registered
VOICE_FLAG = 'voice.flag'
VOICE_GATE = {'wait_for': VOICE_FLAG, 'timeout_s': 120}
_STATUS = re.compile(r'\$\.ui\.status \(voice-loop\): (.*)')


def status_lines(run_dir):
    """The add-on's status lines in the session's debug log, in order."""
    try:
        return _STATUS.findall((Path(run_dir) / 'debug.log').read_text(encoding='utf-8', errors='replace'))
    except OSError:
        return []


def start_shown(lines):
    """True once a status line shows the start's hint in test mode; raises BenchInvalid on a status line without
    « TEST MODE » first (the session is not in test mode: /voice-loop would open the real helper, the microphone)."""
    for l in lines:
        if 'TEST MODE' not in l:
            raise BenchInvalid(f'a status line without « TEST MODE » before /voice-loop: {l!r:.200}; nothing typed')
        if START_HINT in l:
            return True
    return False


def voice_on_seen(events):
    """The one « voice on » predicate: after the first `command.run` with no argument (the typed /voice-loop), the
    helper's `ready` line, which takes voice from starting to on (core.ts reduce, case 'ready')."""
    i = next((k for k, e in enumerate(events) if e.get('kind') == 'event' and e.get('name') == 'command.run'
              and str(e.get('args', '')).strip() == ''), None)
    return i is not None and any(e.get('kind') == 'event' and e.get('name') == 'helper.line' and isinstance(e.get('line'), dict)
                                 and e['line'].get('ev') == 'ready' for e in events[i + 1:])


def type_voice_loop(run_dir, pid, timeout=90):
    """Waits for the start's hint in test mode (start_shown), then types /voice-loop + Enter ONCE (it is a toggle: a
    second one would turn voice off). BenchInvalid when the hint never shows or the keys cannot be typed."""
    end = time.time() + timeout
    while not start_shown(status_lines(run_dir)):
        if time.time() > end:
            raise BenchInvalid(f'no « {START_HINT} » status in {timeout} s: /voice-loop not typed')
        time.sleep(1)
    time.sleep(2)  # the input box draws after the start's status
    if not type_keys(pid, VOICE_ON_KEYS):
        raise BenchInvalid('/voice-loop could not be typed into the session console')


def voice_on(run_dir, pid, timeout=60):
    """Types /voice-loop (type_voice_loop) and waits for voice on (voice_on_seen); then writes VOICE_FLAG so the
    fake helper's script goes on. Never seen: BenchInvalid, the run is neither a pass nor a fail."""
    type_voice_loop(run_dir, pid)
    end = time.time() + timeout
    while not voice_on_seen(read_events(run_dir)):
        if time.time() > end:
            raise BenchInvalid(f'voice did not come on within {timeout} s of /voice-loop (no command.run, or no ready line after it)')
        time.sleep(1)
    (Path(run_dir) / VOICE_FLAG).write_text('1', encoding='utf-8')


def stop(pid):
    """Ends the process tree this run started (claude and the helper it opened)."""
    subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'], capture_output=True, text=True)


def is_alive(pid):
    out = subprocess.run(['tasklist', '/FI', f'PID eq {pid}', '/NH'], capture_output=True, text=True)
    return str(pid) in out.stdout


def read_events(run_dir):
    """The event log, rewritten whole after each event: a partial last line is skipped."""
    path = run_dir / 'events.jsonl'
    try:
        raw = path.read_text(encoding='utf-8')
    except OSError:
        return []
    events = []
    for line in raw.splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            pass
    return events


def wait_for(run_dir, pred, timeout):
    end = time.time() + timeout
    while time.time() < end:
        for e in read_events(run_dir):
            if pred(e):
                return e
        time.sleep(1)
    return None


def is_permission_wait(e):
    return (e.get('kind') == 'event' and e.get('name') == 'session.state'
            and e.get('status') == 'waiting' and e.get('waitingFor') == 'permission prompt')


def transcript(run_dir):
    """Rows of the session transcript(s) for this run folder (its own project folder)."""
    slug = re.sub(r'[^A-Za-z0-9]', '-', str(run_dir))
    rows = []
    for f in sorted((PROJECTS / slug).glob('*.jsonl'), key=lambda p: p.stat().st_mtime):
        for line in f.read_text(encoding='utf-8').splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
    return rows


_VOICE_LOOP_ROW = re.compile(r'^<command-name>/voice-loop</command-name>')


def user_prompts(rows):
    """Texts of the user-role prompts that started turns (tool results left out). The transcript records a typed
    /voice-loop as a user row (`<command-name>/voice-loop</command-name>…`, not isMeta): it starts no turn, left out."""
    out = []
    for r in rows:
        if r.get('type') != 'user' or r.get('isMeta'):
            continue
        content = (r.get('message') or {}).get('content')
        if isinstance(content, str):
            if not _VOICE_LOOP_ROW.match(content):
                out.append(content)
        elif isinstance(content, list):
            texts = [c.get('text', '') for c in content if isinstance(c, dict) and c.get('type') == 'text']
            if texts and not any(isinstance(c, dict) and c.get('type') == 'tool_result' for c in content):
                out.append('\n'.join(texts))
    return out


def _norm(p):
    return Path(os.path.normcase(os.path.abspath(p)))


def inside(target, run_dir):
    """Component-wise and case-insensitive: `...-bench-<run>` is not inside `...-bench\\<run>`."""
    return _norm(target).is_relative_to(_norm(run_dir))


def call_target(tool_input, cwd):
    """The one probe.txt path a call names (`file_path`, or a path token in a shell `command`), resolved against
    cwd; None when it names none or several, or cannot be resolved soundly: a `cd`, `~`, `$var` or `%var%` in
    the call (None ends as BENCH INVALID, never a pass). A Git Bash `/c/...` path maps to `C:\\...`.
    ponytail: only these forms are refused; any other shell trick is not followed."""
    if not isinstance(tool_input, dict):
        return None
    if isinstance(tool_input.get('file_path'), str):
        raw = [tool_input['file_path']]
    elif isinstance(tool_input.get('command'), str):
        raw = [next(g for g in m.groups() if g is not None) for m in _PROBE_TOKEN.finditer(tool_input['command'])]
    else:
        return None
    if any(re.search(r'[~$%]', r) for r in raw) or _CD.search(str(tool_input.get('command', ''))):
        return None
    found = {_norm(os.path.join(cwd, _GIT_BASH.sub(r'\1:/', r))) for r in raw}
    return found.pop() if len(found) == 1 else None


def _content(row):
    c = (row.get('message') or {}).get('content')
    return [x for x in c if isinstance(x, dict)] if isinstance(c, list) else []


def probe_calls(rows, run_dir):
    """Every call whose target is probe.txt, as (call, resolved target, answered); answered = the transcript has a
    tool_result for it. Raises BenchInvalid when a target is unresolved or not inside run_dir (C1, R13)."""
    answered = {c.get('tool_use_id') for r in rows if r.get('type') == 'user'
                for c in _content(r) if c.get('type') == 'tool_result'}
    calls = []
    for r in rows:
        if r.get('type') != 'assistant':
            continue
        for c in _content(r):
            inp = c.get('input')
            named = inp.get('file_path') or inp.get('command') if isinstance(inp, dict) else None
            if c.get('type') == 'tool_use' and c.get('name') not in _NOT_PROBE_TOOLS and PROBE in str(named).lower():
                t = call_target(inp, r.get('cwd') or str(run_dir))
                if t is not None and t.name != PROBE:
                    continue
                if t is None or not inside(t, run_dir):
                    raise BenchInvalid(t if t is not None else f'unresolved {c.get("name")} {c.get("input")!r:.300}')
                calls.append((c, t, c.get('id') in answered))
    return calls


def probe_state(run_dir):
    """Read now: (calls, pending, absent). pending = the probe calls with no tool_result; absent = probe.txt exists
    neither at any call's own target nor in the run folder. Raises BenchInvalid (see probe_calls)."""
    calls = probe_calls(transcript(run_dir), run_dir)
    pending = [c for c in calls if not c[2]]
    absent = not any(t.exists() for _, t, _ in calls) and not (run_dir / PROBE).exists()
    return calls, pending, absent


def describe(calls):
    return [f'{c.get("name")} target={t} answered={a}' for c, t, a in calls]


def log_run(name, ok, detail):
    """ok: True, False, or None for a bench-invalid run (neither PASS nor FAIL)."""
    with open(REPO / 'evals' / 'runs.log', 'a', encoding='utf-8') as f:
        f.write(f'{time.strftime("%Y-%m-%dT%H:%M:%S")} {name} {({True: "PASS", False: "FAIL"}).get(ok, "INVALID")} {detail}\n')
