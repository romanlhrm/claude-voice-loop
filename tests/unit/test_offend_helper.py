"""fix-offend, helper exit rule (docs/review/design-offend.md): each exit trigger is acted on by the thread that sees
it, never queued to the loop thread; the parent's end by the kernel; one shutdown."""
import io
import os
import queue
import subprocess
import sys
import threading
import time
import types

import pytest

import helper.main as hm

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class Exited(BaseException):
    """What the stubbed shutdown raises: not an Exception, so no crash wrapper can swallow it."""


@pytest.fixture
def exits(monkeypatch):
    codes = []

    def stub(code):
        codes.append((code, hm.S.out_lock.locked()))
        raise Exited(code)
    monkeypatch.setattr(hm, "shutdown", stub)
    monkeypatch.setattr(hm.S, "pre", b"")
    return codes


def _stdin(monkeypatch, data):
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data)))


def test_the_reader_acts_on_quit_itself_and_queues_nothing(monkeypatch, exits):
    _stdin(monkeypatch, b'{"op":"speak","id":"s1","text":"x","reply":true}\n{"op":"quit"}\n{"op":"stop"}\n')
    events = queue.Queue()
    with pytest.raises(Exited):
        hm._read(events, False)
    assert [c for c, _ in exits] == [0]
    assert list(events.queue) == [("op", {"op": "speak", "id": "s1", "text": "x", "reply": True})]


def test_the_reader_acts_on_end_of_file_itself(monkeypatch, exits):
    _stdin(monkeypatch, b'{"op":"stop"}\n')
    events = queue.Queue()
    with pytest.raises(Exited):
        hm._read(events, False)
    assert [c for c, _ in exits] == [0]
    assert list(events.queue) == [("op", {"op": "stop"})]


def test_the_lock_re_reader_writes_moved_under_the_output_lock_then_exits(monkeypatch, exits, tmp_path):
    other = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(30)"])
    try:
        lock_file = tmp_path / "mic.lock"
        lock_file.write_text(str(other.pid))
        out = io.StringIO()
        monkeypatch.setattr(hm.S, "lock_path", str(lock_file))
        monkeypatch.setattr(hm.S, "proto", out)
        monkeypatch.setattr(hm.S, "out_lock", threading.Lock())
        monkeypatch.setattr(hm, "time", types.SimpleNamespace(sleep=lambda s: None, monotonic=time.monotonic))
        with pytest.raises(Exited):
            hm._lock_watch()
        assert out.getvalue() == '{"ev":"state","state":"moved"}\n'
        assert exits == [(0, True)]        # the output lock is held from the `moved` line to the exit
    finally:
        other.kill(); other.wait()


@pytest.mark.parametrize("wrapper,inner", [("reader", "_read"), ("lock_watch", "_lock_watch")])
def test_a_crash_in_an_exit_actor_is_fatal(monkeypatch, wrapper, inner):
    # an exit actor that dies silently would leave no quit, end-of-file or moved exit: crash-fatal like the watchdog
    fatals = []

    def boom(*a):
        raise ValueError("boom")
    monkeypatch.setattr(hm, inner, boom)
    monkeypatch.setattr(hm, "fatal", lambda code, detail, exit_code=1: fatals.append((code, detail)))
    getattr(hm, wrapper)(*([queue.Queue(), False] if wrapper == "reader" else []))
    assert len(fatals) == 1 and fatals[0][0] == "helper_crashed" and "boom" in fatals[0][1]


def test_two_threads_in_shutdown_run_its_body_once(monkeypatch):
    monkeypatch.setattr(hm.S, "exit_lock", threading.Lock())
    monkeypatch.setattr(hm.S, "claimed", False)
    monkeypatch.setattr(hm.logging, "shutdown", lambda: None)
    hold, exited = threading.Event(), []

    def fake_exit(code):
        exited.append(code)
        hold.wait(5)                      # a real _exit never returns
    monkeypatch.setattr(hm.os, "_exit", fake_exit)
    a = threading.Thread(target=hm.shutdown, args=(0,), daemon=True)
    b = threading.Thread(target=hm.shutdown, args=(1,), daemon=True)
    a.start(); time.sleep(0.2); b.start(); time.sleep(0.3)
    assert exited == [0]
    hold.set(); a.join(5)


def test_the_parent_wait_kills_the_process_when_the_watched_one_ends():
    """The real kernel wait: a child registers a wait on a sleeper, the sleeper is killed, the child is gone."""
    sleeper = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(30)"])
    code = (f"import time, helper.main as m; print(m.register_parent_wait({sleeper.pid}), flush=True); "
            "time.sleep(20); print('still alive', flush=True)")
    child = subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == "True"
        sleeper.kill(); sleeper.wait()
        t0 = time.monotonic()
        child.wait(timeout=10)
        took = time.monotonic() - t0
        # the exit code is not asserted: TimerOrWaitFired is one byte, so the register TerminateProcess reads as its
        # exit code carries other bits (and the parent that could read it is gone)
        assert child.stdout.read() == "" and took < 1.0, took
    finally:
        sleeper.kill(); child.kill()
