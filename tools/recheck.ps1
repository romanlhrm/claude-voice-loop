<#
.SYNOPSIS
  Re-checks permission parity (E7) and the dialog engine half (E8) after a Claude Code update.

.DESCRIPTION
  E7 and E8 start their turn by a voice « send it », which the add-on answers only with voice_submit true (review A
  K5/S9). Voice starts only with /voice-loop: each of them types it once its session is up and waits for voice on
  (evals\live_common.py voice_on); a run that never sees voice on is BENCH INVALID (exit 2), which fails closed here. They run against a temporary copy of the add-on root (addon\, voice-loop.config.json with voice_submit true,
  phrases.json, checked-version.txt) under the system temp folder, passed to them as VOICE_LOOP_PLUGIN_DIR
  (live_common.ADDON: the plugin folder of the preflight and of tools\live_session.ps1). The repo's
  voice-loop.config.json is never written true (review C KC1): a recheck killed hard (a closed console, a reset) leaves
  at most a temporary folder. The copy is removed afterwards. Runs evals\e7_permission.py then evals\e8_dialog.py,
  each on its own exit code. Both pass, and both printed the same BASE= version: checked-version.txt gets that base
  version, and the script prints that the controller may now set voice_submit true. It never sets voice_submit true.
  Anything else fails closed: E7 or E8 exit 1 (fail), 2 (bench invalid) or any other code, a missing BASE line, E7 and E8
  on two different base versions (an update between the two runs), or an error. Then checked-version.txt is emptied
  (pre-flight S7: empty = not checked) and voice_submit is set to false in voice-loop.config.json (plan E7 row:
  « If parity fails: voice_submit false »), and both are printed. A later pass does not set voice_submit back to true:
  that stays the controller's.
  Exit code 0 only when both pass.
#>
$ErrorActionPreference = 'Stop'
$Repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Py = 'C:\Program Files\Python311\python.exe'
$Claude = "$env:USERPROFILE\.local\bin\claude.exe"
$SubmitPattern = '"voice_submit"\s*:\s*(true|false)'

function Set-Submit([string]$Value) {
    $cfg = Get-Content voice-loop.config.json -Raw
    Set-Content -Path voice-loop.config.json -Value ([regex]::Replace($cfg, $SubmitPattern, "`"voice_submit`": $Value")) -NoNewline
}

function Set-FailClosed([string]$Why) {
    Set-Content -Path checked-version.txt -Value '' -NoNewline
    "RECHECK FAIL: $Why"
    "  checked-version.txt emptied: not checked on any version"
    Set-Submit 'false'
    "  voice_submit set to false in voice-loop.config.json: parity is not shown on this version, so no voice send"
    exit 1
}

function Get-Base($Lines) {
    $m = @($Lines | Select-String '^BASE=(.+)$')
    if (-not $m) { return $null }
    $m[0].Matches[0].Groups[1].Value
}

Push-Location $Repo
$found = $null
$why = $null
$base = $null
$tmp = $null
try {
    $entries = [regex]::Matches((Get-Content voice-loop.config.json -Raw), $SubmitPattern)
    if ($entries.Count -ne 1) {
        "RECHECK REFUSED: $($entries.Count) voice_submit entries in voice-loop.config.json (need exactly one); files untouched"
        exit 2
    }
    $found = $entries[0].Groups[1].Value
    # ANTHROPIC_API_KEY is cleared for this child only (cmd's own copy of the environment).
    "claude --version: $(& cmd /c "set ANTHROPIC_API_KEY=&& $Claude --version")"
    "checked-version.txt: $(Get-Content checked-version.txt -ErrorAction SilentlyContinue)"
    # KC1: the temporary add-on root. A missing addon\ or phrases.json is an error: fails closed.
    $tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("voice-loop-recheck-" + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $tmp | Out-Null
    Copy-Item -Path addon -Destination (Join-Path $tmp 'addon') -Recurse
    Copy-Item -Path phrases.json, checked-version.txt -Destination $tmp
    $cfg = Get-Content voice-loop.config.json -Raw
    Set-Content -Path (Join-Path $tmp 'voice-loop.config.json') -Value ([regex]::Replace($cfg, $SubmitPattern, '"voice_submit": true')) -NoNewline
    "voice_submit found: $found; E7 and E8 run with true in a temporary copy of the add-on root, $tmp; the repo config is not written"
    $env:VOICE_LOOP_PLUGIN_DIR = Join-Path $tmp 'addon'
    $e7 = & $Py evals\e7_permission.py
    $e7Code = $LASTEXITCODE
    $e7
    if ($e7Code -ne 0) { $why = "E7 (exit $e7Code)" }
    else {
        $e8 = & $Py evals\e8_dialog.py
        $e8Code = $LASTEXITCODE
        $e8
        $b7 = Get-Base $e7
        $b8 = Get-Base $e8
        if ($e8Code -ne 0) { $why = "E8 (exit $e8Code)" }
        elseif (-not $b7) { $why = 'E7 printed no BASE line' }
        elseif (-not $b8) { $why = 'E8 printed no BASE line' }
        elseif ($b7 -eq 'None' -or $b8 -eq 'None') { $why = 'no base version in the event log' }
        elseif ($b7 -ne $b8) { $why = "E7 ran on $b7 and E8 on ${b8}: Claude Code changed between the two runs" }
        else { $base = $b7 }
    }
} catch {
    $why = "error: $_"
} finally {
    Remove-Item Env:VOICE_LOOP_PLUGIN_DIR -ErrorAction SilentlyContinue
    if ($tmp) { Remove-Item -Path $tmp -Recurse -Force -ErrorAction SilentlyContinue }
    Pop-Location
}
Push-Location $Repo
try {
    if ($why) { Set-FailClosed $why }
    Set-Content -Path checked-version.txt -Value $base -NoNewline
    "RECHECK PASS: checked-version.txt = $base"
    "  voice_submit is still $found (this script never sets it true): the controller may now set voice_submit true"
    exit 0
} finally {
    Pop-Location
}
