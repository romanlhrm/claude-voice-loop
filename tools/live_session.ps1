<#
.SYNOPSIS
  Starts an interactive Claude Code session in its own console for a live check, and prints PID=<n>.

.DESCRIPTION
  Every variable is set for the child only (Start-Process -Environment), never in the calling shell.
  The child loses ANTHROPIC_API_KEY, every CLAUDECODE / CLAUDE_CODE_* / CLAUDE_PID variable of the
  session that runs the checker, and every VOICE_LOOP_* variable the caller holds; then, unless
  -Launcher is given, it gets VOICE_LOOP_TEST=1 and VOICE_LOOP_EVENT_LOG=<Dir>\events.jsonl, plus
  VOICE_LOOP_HELPER (a JSON array of argv strings running tests\fake_helper.py on -Script) when
  -Script is given (absent: the add-on's real helper), and VOICE_LOOP_AUDIO_DIR with -AudioDir.
  -Launcher runs launcher\claude-voice.cmd and sets no VOICE_LOOP_* variable at all.
  Every session (-Launcher too) also gets --no-chrome and --strict-mcp-config with an empty config: no MCP servers (the
  in-process Chrome server included), no connectors; and --disallowedTools with the outward tools of evals\outward-tools.txt.
  -Dir must lie under C:\dev\claude-voice-loop-bench\ unless -AllowOutsideRoot (E10's settings case only).
  Voice starts only with /voice-loop: the session starts with voice off and no helper. A driver types /voice-loop once
  the session is up and waits for voice on before its first step (evals\live_common.py voice_on); a run by hand types
  it too. This script returns at once (PID=), so it types nothing itself.
#>
param(
    # `default` is not a 2.1.352 choice: `manual` is the mode that asks (preflight K6).
    # acceptEdits is E7's break (Task 1 step 8): with an in-folder target it writes with no question.
    [ValidateSet('manual', 'auto', 'acceptEdits')]
    [string]$Mode = 'manual',
    [string]$Script,
    [Parameter(Mandatory = $true)][string]$Dir,
    [switch]$NoPlugin,
    # KC1 (review C): the plugin folder (live_common.ADDON); recheck passes a temporary copy's addon/. Default: the repo's.
    [string]$PluginDir,
    [switch]$DebugLog,
    [string]$AudioDir,
    [switch]$Launcher,
    [switch]$AllowOutsideRoot
)
$ErrorActionPreference = 'Stop'
$BenchRoot = 'C:\dev\claude-voice-loop-bench\'
$Python = 'C:/Program Files/Python311/python.exe'
$Repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (-not $PluginDir) { $PluginDir = Join-Path $Repo 'addon' }

$Dir = [System.IO.Path]::GetFullPath($Dir)
if (-not $AllowOutsideRoot -and -not $Dir.ToLowerInvariant().StartsWith($BenchRoot.ToLowerInvariant())) {
    Write-Error "refused: -Dir $Dir is not under $BenchRoot"
    exit 2
}
New-Item -ItemType Directory -Force -Path $Dir | Out-Null

# Child-only environment: $null removes a variable from the child.
$envTable = @{ ANTHROPIC_API_KEY = $null; CLAUDECODE = $null; CLAUDE_PID = $null }
Get-ChildItem env: | Where-Object { $_.Name -like 'CLAUDE_CODE_*' -or $_.Name -like 'VOICE_LOOP_*' } |
    ForEach-Object { $envTable[$_.Name] = $null }
# Claude Code 2.1.355 connects its own claude-artifacts server even under --strict-mcp-config: off in a test session.
$envTable['CLAUDE_CODE_DISABLE_ARTIFACT'] = '1'

if (-not $Launcher) {
    $envTable['VOICE_LOOP_TEST'] = '1'
    $envTable['VOICE_LOOP_EVENT_LOG'] = (Join-Path $Dir 'events.jsonl')
    if ($Script) {
        $scriptPath = (Resolve-Path $Script).Path
        $fake = Join-Path $Repo 'tests\fake_helper.py'
        $envTable['VOICE_LOOP_HELPER'] = ConvertTo-Json -Compress @($Python, '-u', $fake, $scriptPath)
    }
    if ($AudioDir) { $envTable['VOICE_LOOP_AUDIO_DIR'] = (Resolve-Path $AudioDir).Path }
}

$claudeArgs = @('--model', 'sonnet', '--permission-mode', $Mode)
if ($DebugLog) { $claudeArgs += @('--debug-file', ('"' + (Join-Path $Dir 'debug.log') + '"')) }
if ($Launcher) {
    $exe = Join-Path $Repo 'launcher\claude-voice.cmd'
    if (-not (Test-Path $exe)) { Write-Error "refused: $exe does not exist"; exit 2 }
} else {
    $exe = (Get-Command claude -CommandType Application | Select-Object -First 1).Source
    if (-not $NoPlugin) { $claudeArgs += @('--plugin-dir', ('"' + $PluginDir + '"')) }
}
# I6: a test session runs with MCP servers and claude.ai connectors off (an empty strict config), the launcher's too: the
# flags go on the command line, never into launcher\claude-voice.cmd. evals reads the debug log to prove it
# (assert_no_mcp_in_debug_log).
$claudeArgs += @('--no-chrome', '--strict-mcp-config', '--mcp-config', ('"' + (Join-Path $Repo 'evals\no-mcp.json') + '"'))
# R5: the outward non-MCP tools (evals\outward-tools.txt, one comma list: the option is variadic) are denied too.
$outward = @(Get-Content (Join-Path $Repo 'evals\outward-tools.txt') | Where-Object { $_.Trim() -and -not $_.StartsWith('#') } | ForEach-Object { $_.Trim() })
if (-not $outward) { Write-Error 'refused: evals\outward-tools.txt names no tool'; exit 2 }
$claudeArgs += @('--disallowedTools', ($outward -join ','))

$p = Start-Process -FilePath $exe -ArgumentList ($claudeArgs -join ' ') -WorkingDirectory $Dir `
    -Environment $envTable -PassThru
Set-Content -Path (Join-Path $Dir 'session.pid') -Value $p.Id
"PID=$($p.Id)"
'VOICE=off: type /voice-loop in the session to turn voice on'
