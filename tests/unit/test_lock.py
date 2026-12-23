import os
import subprocess
import sys

from helper.lock import claim, owner, release


def test_claim_reports_a_live_owner(tmp_path):
    p = tmp_path / "mic.lock"
    child = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(30)"])
    try:
        assert claim(p, child.pid) is None
        assert claim(p, os.getpid()) == child.pid and owner(p) == os.getpid()
    finally:
        child.terminate()
        child.wait()


def test_release_only_by_owner(tmp_path):
    p = tmp_path / "mic.lock"
    claim(p, 111)
    release(p, 222)
    assert owner(p) == 111
    release(p, 111)
    assert owner(p) is None and not p.exists()


def test_dead_owner_is_not_reported(tmp_path):
    p = tmp_path / "mic.lock"
    p.write_text(str(_dead_pid()))
    assert claim(p, os.getpid()) is None


def test_owner_reports_dead_id_and_garbage(tmp_path):
    p = tmp_path / "mic.lock"
    assert owner(p) is None
    dead = _dead_pid()
    p.write_text(str(dead))
    assert owner(p) == dead
    p.write_text("junk")
    assert owner(p) is None


def test_claim_own_id_is_not_a_previous_owner(tmp_path):
    p = tmp_path / "mic.lock"
    claim(p, os.getpid())
    assert claim(p, os.getpid()) is None


def _dead_pid():
    c = subprocess.Popen([sys.executable, "-c", "pass"])
    c.wait()
    return c.pid


def test_claim_refuses_a_garbage_or_empty_file(tmp_path):
    from helper.lock import BUSY
    p = tmp_path / "mic.lock"
    for content in ("junk", ""):
        p.write_text(content)
        assert claim(p, 111) == BUSY
        assert p.read_text() == content  # not overwritten


def test_loser_of_a_same_moment_claim_is_told_the_winner(tmp_path, monkeypatch):
    import helper.lock as lk
    p = tmp_path / "mic.lock"
    real = getattr(lk, "_create", None)
    winner = os.getpid()

    def b_creates_first(path, pid):
        real(path, winner)  # B creates in the gap between A's read and A's create
        return real(path, pid)

    monkeypatch.setattr(lk, "_create", b_creates_first, raising=False)
    assert claim(p, _dead_pid()) == winner
    assert owner(p) == winner


def _flaky(monkeypatch, times):
    n = {"n": 0}
    for name in ("rename", "replace", "open", "remove"):
        real = getattr(os, name)

        def f(*a, _real=real, **k):
            if n["n"] < times:
                n["n"] += 1
                raise PermissionError("in use")
            return _real(*a, **k)

        monkeypatch.setattr(os, name, f)


def test_claim_retries_a_locked_file_then_succeeds(tmp_path, monkeypatch):
    p = tmp_path / "mic.lock"
    p.write_text(str(_dead_pid()))
    _flaky(monkeypatch, 1)
    assert claim(p, 111) is None and owner(p) == 111


def test_claim_that_stays_locked_is_busy_never_raises(tmp_path, monkeypatch):
    from helper.lock import BUSY
    p = tmp_path / "mic.lock"
    p.write_text(str(_dead_pid()))
    _flaky(monkeypatch, 10**6)
    assert claim(p, 111) == BUSY


def test_release_that_stays_locked_gives_up_silently(tmp_path, monkeypatch):
    p = tmp_path / "mic.lock"
    claim(p, 111)
    _flaky(monkeypatch, 10**6)
    release(p, 111)  # must not raise


def test_release_of_foreign_claim_does_not_touch_the_file(tmp_path, monkeypatch):
    p = tmp_path / "mic.lock"
    claim(p, 111)
    calls = []
    real = os.rename
    monkeypatch.setattr(os, "rename", lambda *a: (calls.append(a), real(*a))[1])
    release(p, 222)
    assert calls == [] and owner(p) == 111


def test_claim_and_release_leave_no_stray_files(tmp_path):
    p = tmp_path / "mic.lock"
    claim(p, 111)
    release(p, 222)
    release(p, 111)
    assert list(tmp_path.iterdir()) == []


def test_release_of_foreign_claim_keeps_it_in_place(tmp_path):
    p = tmp_path / "mic.lock"
    claim(p, 111)
    release(p, 222)
    assert p.read_text() == "111" and [f.name for f in tmp_path.iterdir()] == ["mic.lock"]


def test_put_back_retries_a_create_that_first_fails_transiently(tmp_path, monkeypatch):
    import helper.lock as lk
    p = tmp_path / "mic.lock"
    _flaky(monkeypatch, 1)
    assert lk.restore(p, 222) is True and owner(p) == 222
