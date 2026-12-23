"""The add-on's allow-list (plan: Trust boundary; Input contract point 3; Task 8 step 5).

Runs `claude plugin validate addon --json` and fails if any module hooks an event or makes a call outside Input
contract point 3, or if the plugin provides anything but hook modules (classic hooks, MCP servers, gating hooks...:
deny by default). Then fails on any file under addon/ outside the stated list (PLACES: the manifest, hooks.json,
script files directly in hooks/, types/, tsconfig.json, the host-generated .claude-plugin/types/), and greps every script file under addon/, test files
and declaration files (*.d.ts) included, but the host-generated declarations under .claude-plugin/, for the Trust boundary's second-check strings (http as the quoted literals of preflight R9; `wait: false`,
a quoted `wait` key and `fetch(` as regexes so a spacing change does not slip past). Any hit, an unreadable report,
or a report that lists no module fails.
Limit (review C KC2, ruled an observation): the add-on's code is written by this build, so the scan guards a slip,
not code written to get past it; an alias (`const f = globalThis.fetch`, `args.wait = false`) passes the scan
(pinned in test_allowlist_pin.py). The kit pin on the exact submit argument is the runtime net for `wait`.

Usage: python tools/check_allowlist.py [path to claude.exe]
Exit 0 and one PASS line, or exit 1 and one FAIL line per finding.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ADDON = ROOT / 'addon'

HOOKS = {
    'session.start', 'session.end', 'session.state', 'turn.complete', 'prompt.edit', 'prompt.compose', 'command.run',
}
CALLS = {
    'prompt.read', 'prompt.fill', 'prompt.submit', 'process.open', 'process.read', 'process.send', 'process.close',
    'ui.status', 'command.register', 'env.get', 'fs.read', 'fs.write', 'session.version', 'clock.now', 'clock.every',
    # validate lists it for a module that calls only $.process.open (docs/api-check.md, Task 1); the grep below
    # still fails on it in the source.
    'process.spawn',
}
GREP = [(s, re.escape(s)) for s in (
    'tool.check', 'tool.call', 'PermissionRequest', 'PreToolUse', 'ui.ask', 'ui.key', 'turn.abort', 'config.set',
    'agent.', 'process.run', 'process.spawn', 'consent', "'http", '"http', '`http', '.claude-plugin',
)] + [('wait: false', r'\bwait\s*:\s*false|[{,]\s*[\'"]?wait[\'"]?\s*:'), ('fetch(', r'\bfetch\s*\(')]
# K1 (review C, class ruling): every script file under addon/ is scanned, whatever its folder or name.
SCRIPTS = {'.ts', '.mts', '.cts', '.tsx', '.js', '.mjs', '.cjs', '.jsx'}
# O1 / K9 class: the only files addon/ may hold. Anything else (a plugin-root settings.json, a lib/ folder, a
# subfolder of hooks/) fails without a live probe of what the host would make of it.
# R4 (ruled): the host generates a gitignored .claude-plugin/types/ (.gitignore, tsconfig.json, */index.d.ts); a hooks/
# script may not be a declaration file, whatever the case of its name (KD1).
PLACES = re.compile(r'\.claude-plugin/plugin\.json|hooks/hooks\.json|hooks/[^/]+(?<![.][dD])\.(?:%s)|types/[^/]+|tsconfig\.json'
                    r'|\.claude-plugin/types/(?:\.gitignore|tsconfig\.json|[^/]+/index\.d\.ts)'
                    % '|'.join(s[1:] for s in SCRIPTS))


def claude_exe(argv):
    if len(argv) > 1:
        return argv[1]
    found = shutil.which('claude')
    return found or str(Path.home() / '.local' / 'bin' / 'claude.exe')


def validate_report(exe):
    env = {k: v for k, v in os.environ.items() if k != 'ANTHROPIC_API_KEY'}
    done = subprocess.run([exe, 'plugin', 'validate', str(ADDON), '--json'], capture_output=True, text=True,
                          encoding='utf-8', errors='replace', env=env, timeout=300)
    if done.returncode != 0:
        raise ValueError(f'validate exited {done.returncode}: {done.stderr.strip()[:500]}')
    return json.loads(done.stdout)


def report_findings(report):
    """One finding per hook or call outside the lists; a report with no module, or a module with no hook, fails."""
    findings = []
    modules = [m for c in report.get('contents', []) for m in (c.get('modules') or [])]
    if not modules:
        return ['the validate report lists no hooks module']
    for key, value in (report.get('provides') or {}).items():
        if key != 'modules' and value:
            findings.append(f'the plugin provides {key} outside the hooks module: {value}')
    for where, entry in [('manifest', report.get('manifest') or {})] + [(c.get('file', '?'), c) for c in report.get('contents', [])]:
        if entry.get('gatingHooks'):
            findings.append(f'{where}: gatingHooks {entry["gatingHooks"]} are outside Input contract point 3')
    for m in modules:
        name = m.get('module', '?')
        uses = m.get('uses') or {}
        events = uses.get('events') or []
        calls = uses.get('calls') or []
        if not events:
            findings.append(f'{name}: the report lists no hook (format changed?)')
        if not calls:
            findings.append(f'{name}: the report lists no call on $ (format changed?)')
        findings += [f'{name}: hook {e} is outside Input contract point 3' for e in events if e not in HOOKS]
        findings += [f'{name}: call $.{c} is outside Input contract point 3' for c in calls if c not in CALLS]
    return findings


def sources(root=None):
    # KD1: a .d.ts module runs like any other (the kit runs its top-level code), so it is scanned; only the
    # host-generated declarations under .claude-plugin/ are skipped
    base = root or ADDON

    def generated(p):
        rel = p.relative_to(base).as_posix().lower()
        return rel.startswith('.claude-plugin/') and rel.endswith('.d.ts')
    return sorted(p for p in base.rglob('*') if p.is_file() and p.suffix.lower() in SCRIPTS and not generated(p))


def placement_findings(root=None):
    base = root or ADDON
    return [f'{p.relative_to(base).as_posix()}: a file outside the stated list of addon/ (manifest, hooks.json, '
            f'hooks/ scripts, types/, tsconfig.json)'
            for p in sorted(base.rglob('*')) if p.is_file() and not PLACES.fullmatch(p.relative_to(base).as_posix())]


def grep_findings(root=None):
    """Matches on the whole file text (a regex's \\s spans a line break), reported with the line of the match."""
    findings = []
    for path in sources(root):
        text = path.read_text(encoding='utf-8')
        shown = path.relative_to(ROOT).as_posix() if ROOT in path.parents else path.as_posix()
        for label, rx in GREP:
            findings += [f'{shown}:{text.count(chr(10), 0, m.start()) + 1}: {label!r}' for m in re.finditer(rx, text)]
    return findings


def main(argv):
    try:
        report = validate_report(claude_exe(argv))
    except (OSError, ValueError, subprocess.SubprocessError) as err:
        print(f'FAIL allow-list: cannot read the validate report: {err}')
        return 1
    findings = report_findings(report) + placement_findings() + grep_findings()
    for f in findings:
        print(f'FAIL allow-list: {f}')
    if findings:
        return 1
    print('PASS allow-list: every hook and call is in Input contract point 3; no second-check string in the source')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
