"""Integration fixtures: a real helper process per test, fed WAV files instead of the mic
(S4: always --audio-dir, so a test never opens the real mic), the speaker is real.

K1: the fixture must NOT set HF_HUB_OFFLINE: main.py sets it, and the no-socket test proves it.
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil
import pytest

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))
from make_audio import wav_for  # noqa: E402


def pytest_configure(config):
    config.addinivalue_line("markers", "integration: starts a real helper (models, speaker)")


def pytest_collection_modifyitems(items):
    for it in items:
        if Path(str(it.fspath)).parent == Path(__file__).parent:
            it.add_marker(pytest.mark.integration)


def wait_for_pid_file(path, timeout):
    """The integer in the file once it exists (the file is written at once, whole)."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            return int(Path(path).read_text().strip())
        except (OSError, ValueError):
            time.sleep(0.05)
    raise AssertionError(f"{path} did not appear in {timeout} s")


def wait_gone(pid, timeout):
    end = time.time() + timeout
    while time.time() < end:
        if not psutil.pid_exists(pid):
            return True
        time.sleep(0.05)
    return False


def kill_quietly(pid):
    """Only for a process this test started."""
    try:
        psutil.Process(pid).kill()
    except psutil.Error:
        pass


def base_config():
    return json.loads((ROOT / "voice-loop.config.json").read_text(encoding="utf-8"))


def helper_argv(python):
    """The one helper start command of the suite: the add-on's own (register.ts loadFiles, H7: -E -s)."""
    return [python, "-E", "-s", "-u", "-m", "helper.main"]


class H:
    def __init__(self, cmd, lock_path, log_dir, audio_dir, env_extra=None):
        self.lock_file, self.log_dir, self.audio_dir = Path(lock_path), Path(log_dir), Path(audio_dir)
        self.history, self._times = [], []
        self.ready_time = self.exit_time = None
        self._cursor, self._n = 0, 0
        self._mu = threading.Lock()
        self.proc = subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL,
                                     env={**self._env(), **(env_extra or {})})
        self.pid = self.proc.pid
        threading.Thread(target=self._read, daemon=True).start()

    @staticmethod
    def _env():
        env = {k: v for k, v in os.environ.items() if k not in ("HF_HUB_OFFLINE", "HF_HUB_DISABLE_TELEMETRY")}
        env["PYTHONIOENCODING"] = "utf-8"
        return env

    def _read(self):
        for raw in self.proc.stdout:
            try:
                ev = json.loads(raw.decode("utf-8"))
            except ValueError:
                ev = {"ev": "garbage", "raw": raw.decode("utf-8", "replace")}
            with self._mu:
                self.history.append(ev)
                self._times.append(time.monotonic())
                if ev.get("ev") == "ready":
                    self.ready_time = self._times[-1]
        self.exit_time = time.monotonic()

    def _last_state(self):
        with self._mu:
            for e in reversed(self.history):
                if e.get("ev") == "state":
                    return e["state"]
        return None

    def events(self, until, timeout):
        match = until if callable(until) else (lambda e, n=until: e.get("ev") == n)
        end = time.time() + timeout
        while True:
            with self._mu:
                for i in range(self._cursor, len(self.history)):
                    if match(self.history[i]):
                        got = self.history[self._cursor:i + 1]
                        self._cursor = i + 1
                        return got
            if time.time() > end:
                raise AssertionError(f"no matching event in {timeout} s; history from cursor: "
                                     f"{self.history[self._cursor:][-12:]}")
            time.sleep(0.02)

    def say_now(self, text):
        self._n += 1
        tmp = self.audio_dir / f"{self._n:04d}_{abs(hash(text)) % 10**6}.tmp"
        shutil.copyfile(wav_for(text), tmp)
        tmp.replace(tmp.with_suffix(".wav"))

    def say(self, text):
        end = time.time() + 120
        while self._last_state() not in ("listening", "paused"):
            assert time.time() < end, f"helper never listened; history: {self.history[-8:]}"
            time.sleep(0.02)
        self.say_now(text)

    def send(self, op):
        self.proc.stdin.write((json.dumps(op, ensure_ascii=False) + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def close_stdin(self):
        self.proc.stdin.close()

    def wait(self, timeout):
        try:
            return self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            return None

    def log_text(self):
        try:
            return (self.log_dir / "helper.log").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def stop(self):
        if self.proc.poll() is None:
            try:
                self.proc.stdin.close()
            except OSError:
                pass
            if self.wait(5) is None:
                self.proc.kill()
                self.proc.wait()


@pytest.fixture
def helper_factory(tmp_path):
    made = []

    def factory(flags=(), wait_ready=True, paths_of=None, env=None, **config_overrides):
        n = len(made)
        cfg = base_config()
        base = paths_of if paths_of is not None else None
        cfg["lock_path"] = str(base.lock_file if base else tmp_path / "mic.lock")
        cfg["log_dir"] = str(base.log_dir if base else tmp_path / "logs")
        cfg.update(config_overrides)
        audio = tmp_path / f"audio{n}"
        audio.mkdir()
        cfg_file = tmp_path / f"config{n}.json"
        cfg_file.write_text(json.dumps(cfg), encoding="utf-8")
        cmd = [*helper_argv(cfg["python"]), "--config", str(cfg_file), "--audio-dir", str(audio), *flags]
        h = H(cmd, cfg["lock_path"], cfg["log_dir"], audio, env)
        made.append(h)
        if wait_ready:
            h.events(until="ready", timeout=90)
        return h

    yield factory
    for h in made:
        h.stop()


@pytest.fixture
def helper(helper_factory):
    return helper_factory()
