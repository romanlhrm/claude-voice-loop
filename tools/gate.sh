#!/usr/bin/env bash
# The one-command gate: bash tools/gate.sh (from anywhere; it runs from the repo root).
# Six stages, each on its own exit code with no pipe: one PASS or FAIL line per stage, exit 1 on the first failure.
# The integration stage starts real helpers (Parakeet, Silero, Kokoro) and plays sound.
# The single-definition stage is Task 11's test: FAIL (never SKIP or PASS) when tests/unit/test_single_definition.py is absent.
cd "$(dirname "$0")/.." || exit 1
PY="/c/Program Files/Python311/python.exe"
LOGS="$(mktemp -d)"

stage() {  # stage <name> <command...>
  local name="$1"; shift
  "$@" > "$LOGS/$name.log" 2>&1
  local code=$?
  if [ "$code" -eq 0 ]; then
    echo "PASS $name"
  else
    echo "FAIL $name (exit $code), log $LOGS/$name.log; last lines:"
    tail -n 25 "$LOGS/$name.log"
    exit 1
  fi
}

stage unit "$PY" -m pytest tests/unit -q
stage integration "$PY" -m pytest tests/integration -q
stage validate claude plugin validate addon
stage kit claude plugin test addon
stage allow-list "$PY" tools/check_allowlist.py
if [ -f tests/unit/test_single_definition.py ]; then
  stage single-definition "$PY" -m pytest tests/unit/test_single_definition.py -q
else
  echo "FAIL single-definition: tests/unit/test_single_definition.py is absent"
  exit 1
fi
echo "GATE PASS"
