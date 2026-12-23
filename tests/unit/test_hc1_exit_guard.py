"""HC1: a unit test that reaches the helper's real exit (os._exit) must fail the run, never end pytest with exit 0."""
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

SCRATCH = '''
import io, queue, sys
import helper.main as hm

def test_the_real_reader_on_quit(monkeypatch):
    monkeypatch.setattr(hm.S, "pre", b"")
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b'{"op":"quit"}\\n')))
    hm.reader(queue.Queue(), False)

def test_after_it():
    assert True
'''


def test_a_test_reaching_the_real_exit_fails_the_run(tmp_path):
    shutil.copy(os.path.join(ROOT, "tests", "unit", "conftest.py"), tmp_path / "conftest.py")
    (tmp_path / "test_scratch.py").write_text(SCRATCH, encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(tmp_path)],
                       cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert r.returncode == 1, (r.returncode, r.stdout[-2000:], r.stderr[-2000:])
    assert "1 failed, 1 passed" in r.stdout, r.stdout[-2000:]
