"""Scripted stand-in for the voice helper, for live checks and add-on tests.

Usage: python -u fake_helper.py <script.jsonl>

Each script line is one JSON object:
  {"after_s": 2, "line": {...}}                 write one protocol line after the delay
  {"after_s": 0, "lines": [{...}, {...}]}       write several lines in ONE write
  {"after_s": 0, "line": {...}, "split": true}  write one line in TWO writes
  {"wait_for": "flag-name", "timeout_s": 200}   wait until <script dir>/<flag-name> exists
Every line received on stdin is appended to <script>.received. After the script the
helper stays until stdin closes (the add-on's quit), as the real helper does.
"""
import json
import sys
import threading
import time
from pathlib import Path


def _write(text):
    sys.stdout.write(text)
    sys.stdout.flush()


def _pump(received):
    with open(received, 'a', encoding='utf-8') as f:
        for line in sys.stdin:
            f.write(line if line.endswith('\n') else line + '\n')
            f.flush()


def main(script):
    script = Path(script)
    received = Path(str(script) + '.received')
    reader = threading.Thread(target=_pump, args=(received,), daemon=True)
    reader.start()
    for raw in script.read_text(encoding='utf-8').splitlines():
        if not raw.strip():
            continue
        step = json.loads(raw)
        if 'wait_for' in step:
            end = time.time() + step.get('timeout_s', 120)
            while not (script.parent / step['wait_for']).exists() and time.time() < end:
                time.sleep(0.2)
            continue
        time.sleep(step.get('after_s', 0))
        if 'lines' in step:
            _write(''.join(json.dumps(x) + '\n' for x in step['lines']))
        elif step.get('split'):
            text = json.dumps(step['line']) + '\n'
            half = len(text) // 2
            _write(text[:half])
            time.sleep(0.05)
            _write(text[half:])
        else:
            _write(json.dumps(step['line']) + '\n')
    reader.join()


if __name__ == '__main__':
    main(sys.argv[1])
