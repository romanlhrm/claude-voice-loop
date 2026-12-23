"""The voice helper: python -u -m helper.main --config <file> [--lock-path <file>]
[--log-dir <folder>] [--audio-dir <folder>] [--block-net] [--audio-fault <kind>@<s>] [--hf-home <folder>]

Protocol 1 on stdin and stdout, one JSON object per line. Order (the Windows load-order
trap and plan clause C15): config -> parent watchdog and parent wait -> lock claim -> wait for the old
owner -> memory check -> load and warm every engine -> only then the input reader, the
capture, the timer and the lock re-reader -> Loop.start().
"""
import os

# H7: the environment is untrusted (plan, trust boundary). Python and the libraries read their own
# switches from it (LOG_LEVEL, PHONEMIZER_ESPEAK_LIBRARY, HF_*, ONNX_PROVIDER, ORT_*, SD_ENABLE_ASIO,
# COVERAGE_PROCESS_START, ...). Before any other import every variable is deleted: the allow-list
# of inherited names is empty (searched 19 Dec 2026: the helper loads, speaks and passes the
# integration suite with none). The three it cannot start without (SYSTEMROOT, PATH, HF_HOME) are
# set below from the shell's known folders, never inherited; HF_HUB_* are its own constants.
os.environ.clear()

# K1: local only. A missing model fails, it never downloads. Before any model import.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

import ctypes
import sys
import uuid
from ctypes import wintypes


def known_folder(guid):
    """A Windows known folder's path from the shell, never from the environment."""
    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort),
                    ("d", ctypes.c_ubyte * 8)]
    g = GUID.from_buffer_copy(uuid.UUID(guid).bytes_le)
    shell, ole = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")
    shell.SHGetKnownFolderPath.argtypes = [ctypes.POINTER(GUID), wintypes.DWORD, wintypes.HANDLE,
                                           ctypes.POINTER(ctypes.c_void_p)]
    ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    p = ctypes.c_void_p()
    if shell.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) != 0:
        raise OSError("SHGetKnownFolderPath failed")
    try:
        return ctypes.wstring_at(p.value)
    finally:
        ole.CoTaskMemFree(p)


# H7: Winsock (imported by huggingface_hub) cannot start without SYSTEMROOT: with none, the
# recogniser load fails with WinError 10106. Its value comes from the shell, not the environment
# (Winsock's provider DLL paths expand %SystemRoot%).
os.environ["SYSTEMROOT"] = known_folder("F38BF404-1D43-42F2-9305-67DE0B28FC23")                 # FOLDERID_Windows
# H7: sounddevice reads os.environ["PATH"] (ctypes.util.find_library; KeyError without it) and loads
# the first portaudio.dll found on it: an inherited PATH could load any DLL. Only the system folders.
os.environ["PATH"] = os.pathsep.join([known_folder("1AC14E77-02E7-4E5D-B744-2EB1AE5198B7"),      # FOLDERID_System
                                      os.environ["SYSTEMROOT"]])
# H7: the model cache is the profile's, never one an environment variable names.
os.environ["HF_HOME"] = os.path.join(known_folder("5E6C858F-0E22-4760-9AFE-EA3317B67173"),   # FOLDERID_Profile
                                     ".cache", "huggingface")
# H7: only python's -E -s stop PYTHON* variables and %APPDATA% choosing sys.path (a usercustomize.py
# or .pth file there runs before this line, even under -E). When started with -s, the user site
# packages (psutil, the model runtimes) come from the known Roaming folder instead, after the scrub
# above, so the .pth files in it see the scrubbed environment. Without -s the folder is already there.
_user_site = os.path.join(known_folder("3EB685DB-65F9-4CF6-A03A-E3EF65729F3D"),               # FOLDERID_RoamingAppData
                          "Python", f"Python{sys.version_info[0]}{sys.version_info[1]}", "site-packages")
if os.path.normcase(_user_site) not in {os.path.normcase(p) for p in sys.path}:
    import site
    site.addsitedir(_user_site)

import argparse
import collections
import json
import logging
import queue
import threading
import time

import psutil

from . import lock
from .protocol import decode, encode

log = logging.getLogger("voice.helper.main")
T0 = time.monotonic()

REQUIRED = {  # key -> (kind, minimum or None); "unit" is a number in [0, 1]
    "python": "str", "kokoro_model": "str", "kokoro_voices": "str", "voice": "str", "lang": "str",
    "vad_start": "unit", "vad_end": "unit", "silence_s": "pos", "max_utterance_s": "pos",
    "preroll_s": "nonneg", "after_speech_s": "nonneg", "min_free_mb": "nonneg",
    "lock_path": "str", "log_dir": "str", "voice_submit": "bool", "voice_stop": "str",
    "debug_transcripts": "bool",
}


class S:                                # the process's shared state
    proto = None
    out_lock = threading.Lock()
    lock_path = None
    claimed = False
    reader_started = False
    peek_lock = threading.Lock()
    pre = b""                           # input the watchdog read during the load; the reader parses it first
    exit_lock = threading.Lock()        # one exit: a second thread reaching shutdown waits for the first's _exit
    wait = None                         # the parent-wait handle, kept for the process's life


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)   # bound now: no library load later
_k32.PeekNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                               ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
_k32.PeekNamedPipe.restype = wintypes.BOOL
_k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.RegisterWaitForSingleObject.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.HANDLE, ctypes.c_void_p,
                                             ctypes.c_void_p, wintypes.ULONG, wintypes.ULONG]
_k32.RegisterWaitForSingleObject.restype = wintypes.BOOL
ERROR_BROKEN_PIPE = 109
SYNCHRONIZE, INFINITE, WT_EXECUTEONLYONCE = 0x00100000, 0xFFFFFFFF, 0x8


def emit(line):
    with S.out_lock:
        try:
            S.proto.write(line + "\n")
            S.proto.flush()
        except (OSError, ValueError):
            shutdown(1)        # the pipe is gone: nobody is listening; the lock claim goes too


def emit_error(code, detail):
    emit(encode("error", code=code, detail=detail))


def shutdown(code):
    """Every exit path but the parent's end (register_parent_wait): release this helper's own lock claim, flush,
    leave. One-shot: the exit actors run on several threads, and a second one to arrive waits for the first's _exit."""
    S.exit_lock.acquire()
    try:
        if S.claimed:
            lock.release(S.lock_path, os.getpid())
        logging.shutdown()
    finally:
        os._exit(code)


def fatal(code, detail, exit_code=1):
    log.error("fatal %s: %s", code, detail)
    emit_error(code, detail)
    shutdown(exit_code)


# ---- config and paths -----------------------------------------------------------------------

def local_app_data():
    """K3: the known folder, never the environment (a settings `env` block can change that)."""
    return known_folder("F1B32785-6FBA-4FCF-9D55-7B8E7F157091")   # FOLDERID_LocalAppData


def expand(path):
    if "%LOCALAPPDATA%" in path.upper():
        i = path.upper().index("%LOCALAPPDATA%")
        path = path[:i] + local_app_data() + path[i + len("%LOCALAPPDATA%"):]
    return os.path.normpath(path)


def _isnum(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v


def read_config(path):
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError) as e:
        fatal("bad_config", f"config file {path}: {e}", 2)
    if not isinstance(cfg, dict):
        fatal("bad_config", f"config file {path}: not a JSON object", 2)
    for key, kind in REQUIRED.items():
        v = cfg.get(key)
        ok = {"str": isinstance(v, str) and v != "",
              "bool": isinstance(v, bool),
              "unit": _isnum(v) and 0 <= v <= 1,
              "pos": _isnum(v) and v > 0,
              "nonneg": _isnum(v) and v >= 0}[kind]
        if not ok:
            fatal("bad_config", f"{key}: missing or wrong ({kind}), got {v!r}", 2)
    return cfg


# ---- watchdog, threads -----------------------------------------------------------------------

def _peek():
    """Non-blocking peek at stdin: the number of bytes waiting, or -1 when the pipe is broken
    (Windows reports a broken pipe only once it is empty, so waiting bytes must be read first)."""
    import msvcrt
    h = msvcrt.get_osfhandle(0)
    avail = wintypes.DWORD()
    if _k32.PeekNamedPipe(h, None, 0, None, ctypes.byref(avail), None):
        return avail.value
    return -1 if ctypes.get_last_error() == ERROR_BROKEN_PIPE else 0


def _quit_waiting(data):
    return any((decode(l.decode("utf-8", errors="replace").strip()) or {}).get("op") == "quit"
               for l in data.split(b"\n")[:-1])


def watchdog(parent):
    """Every 2 s (the first check at once): the parent is gone -> exit. Only until the reader
    starts: read what waits on the input pipe (exactly the bytes the peek reports, so the read
    cannot block) into S.pre, exit on a `quit` line, exit when the pipe is closed. After that
    the reader's end-of-file covers the pipe, and a peek could wait behind its blocked read.
    Any unexpected error is fatal: the process never runs without its parent and pipe guard."""
    try:
        _watch(parent)
    except Exception as e:
        log.exception("watchdog failed")
        fatal("helper_crashed", f"watchdog: {type(e).__name__}: {e}")


def _watch(parent):
    while True:
        if parent is not None and not parent.is_running():
            log.info("parent process gone")
            shutdown(0)
        with S.peek_lock:
            while not S.reader_started:
                n = _peek()
                if n < 0:
                    log.info("input pipe closed during load")
                    shutdown(0)
                if n == 0:
                    break
                S.pre += os.read(0, n)
                if _quit_waiting(S.pre):
                    log.info("quit during load")
                    shutdown(0)
        time.sleep(2)


def register_parent_wait(pid):
    """H2, clause 6: the parent's end kills this process from a thread-pool thread, with no GIL and no Python: the
    wait's callback WAITORTIMERCALLBACK(ctx, fired) is TerminateProcess itself, called as TerminateProcess(ctx = -1,
    the current process; fired = 0, the exit code) under the x64 calling convention. It skips the lock release;
    claim() takes over a dead owner's id (lock.py). The watchdog stays as the backstop. True when registered."""
    ph = _k32.OpenProcess(SYNCHRONIZE, False, pid)
    S.wait = wintypes.HANDLE()
    if ph and _k32.RegisterWaitForSingleObject(ctypes.byref(S.wait), ph,
                                               ctypes.cast(_k32.TerminateProcess, ctypes.c_void_p),
                                               ctypes.c_void_p(-1), INFINITE, WT_EXECUTEONLYONCE):
        return True
    log.warning("parent wait not registered (error %d): the watchdog alone covers it", ctypes.get_last_error())
    return False


def reader(events, debug):
    """Crash-fatal like the watchdog: the reader is an exit actor (quit, end of file)."""
    try:
        _read(events, debug)
    except Exception as e:
        log.exception("reader failed")
        fatal("helper_crashed", f"reader: {type(e).__name__}: {e}")


def _read(events, debug):
    """Parses lines, queues ops. The bytes the watchdog already read come first. Clause 6: `quit` and end of file
    are acted on here, never queued behind the loop thread's engine call (H2)."""
    bad = 0
    pre, S.pre = S.pre, b""
    tail = pre[pre.rfind(b"\n") + 1:]                  # a line the pipe has not finished yet
    lines = pre[:len(pre) - len(tail)].splitlines(keepends=True)

    def source():
        yield from lines
        first = True
        for raw in sys.stdin.buffer:
            yield tail + raw if first else raw
            first = False
        if first and tail:
            yield tail
    for raw in source():
        line = raw.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        op = decode(line)
        if op is None:
            bad += 1
            log.warning("ignored input line (%d so far)", bad)
            continue
        if op.get("op") == "quit":
            log.info("exit: quit")
            shutdown(0)
        if debug and op.get("op") == "speak":
            log.debug("speak: %s", op.get("text"))
        events.put(("op", op))
    log.info("input pipe closed")
    shutdown(0)


def capture(source, frames, events):
    """Only reads the source into a bounded deque (the oldest frame is dropped when full)."""
    try:
        while True:
            frames.append(source.read())
            events.put(("frame",))
    except Exception:
        log.exception("audio source failed")     # the loop's no_mic watchdog reports it


def ticker(events):
    while True:
        time.sleep(0.5)
        events.put(("tick",))


def lock_watch():
    """Crash-fatal like the watchdog: the lock re-reader is an exit actor (moved)."""
    try:
        _lock_watch()
    except Exception as e:
        log.exception("lock re-reader failed")
        fatal("helper_crashed", f"lock re-reader: {type(e).__name__}: {e}")


def _lock_watch():
    """H5: a live other owner in the lock file is acted on here, not behind the loop thread's engine call, so a
    newcomer's 5 s wait never runs out on a busy old helper. The utterance in hand is lost (voice has moved)."""
    me = os.getpid()
    while True:
        time.sleep(1)
        o = lock.owner(S.lock_path)
        if o is not None and o != me and psutil.pid_exists(o):
            log.info("lock taken by process %d", o)
            # held to the exit, so no line can follow `moved`; a writer blocked on a full pipe cannot hold the move
            if S.out_lock.acquire(timeout=1):
                try:
                    S.proto.write(encode("state", state="moved") + "\n")
                    S.proto.flush()
                except (OSError, ValueError):
                    pass
            shutdown(0)


def block_net():
    """Test guard: a Python-socket attempt (connect, or a name lookup, which comes first)
    is logged as `connect attempt <host>` and refused. Limit: Python sockets only; native
    code (onnxruntime, WinHTTP) is not covered."""
    import socket

    def blocked(self, address, *a):
        host = address[0] if isinstance(address, tuple) else address
        log.error("connect attempt %s", host)
        raise OSError(f"network blocked: {host}")

    def blocked_lookup(host, *a, **k):
        log.error("connect attempt %s", host)
        raise OSError(f"network blocked: {host}")
    socket.socket.connect = blocked
    socket.socket.connect_ex = blocked
    socket.getaddrinfo = blocked_lookup


# ---- run -------------------------------------------------------------------------------------

def run(args):
    S.proto = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n", buffering=1)
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8")
    cfg = read_config(args.config)

    lock_path, log_dir = expand(args.lock_path or cfg["lock_path"]), expand(args.log_dir or cfg["log_dir"])
    try:
        os.makedirs(log_dir, exist_ok=True)
        os.makedirs(os.path.dirname(lock_path) or ".", exist_ok=True)
    except OSError as e:
        fatal("bad_config", f"lock_path or log_dir cannot be created: {e}", 2)
    S.lock_path = lock_path
    handler = logging.FileHandler(os.path.join(log_dir, "helper.log"), encoding="utf-8")   # the one log handle
    os.dup2(handler.stream.fileno(), 1)   # library prints can never corrupt the protocol: stdout and stderr are the log
    os.dup2(handler.stream.fileno(), 2)
    handler.setFormatter(logging.Formatter("%(asctime)s %(process)d %(name)s %(levelname)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    if cfg["debug_transcripts"]:
        logging.getLogger("voice").setLevel(logging.DEBUG)
    log.info("helper starting, pid %d", os.getpid())
    if args.block_net:
        block_net()
    fault = None
    if args.audio_fault:
        try:
            kind, after = args.audio_fault.split("@")
            fault = (kind, float(after))
            assert kind in ("stall", "zeros", "raise")
        except (ValueError, AssertionError):
            fatal("bad_config", f"--audio-fault {args.audio_fault!r}: expected stall|zeros|raise@seconds", 2)

    try:
        parent = psutil.Process(os.getppid())
    except psutil.Error:
        parent = None
    threading.Thread(target=watchdog, args=(parent,), daemon=True).start()
    if parent is not None:
        register_parent_wait(parent.pid)

    # C15: claim the lock, wait for a live old owner to go, check memory, then load.
    me = os.getpid()
    owner = lock.claim(lock_path, me)
    S.claimed = True
    if owner == lock.BUSY:
        fatal("mic_busy", f"the lock file {lock_path} cannot be read or is held: delete it, then start voice again")
    if owner is not None:
        deadline = time.monotonic() + 5
        while psutil.pid_exists(owner) and time.monotonic() < deadline:
            time.sleep(0.1)
        if psutil.pid_exists(owner):
            lock.release(lock_path, me)             # the live owner keeps its claim: put its id back
            S.claimed = False
            if not lock.restore(lock_path, owner):
                log.warning("could not put the owner's id back in %s", lock_path)
            fatal("mic_busy", f"process {owner} holds the mic and did not let go within 5 s (lock file {lock_path})")
    free = psutil.virtual_memory().available / 1048576
    if free < cfg["min_free_mb"]:
        fatal("low_memory", f"{free:.0f} MB free, {cfg['min_free_mb']} MB needed")
    if args.hf_home:                        # test flag (argv, not the environment): another model cache
        os.environ["HF_HOME"] = args.hf_home

    try:
        from . import engines
        from .loop import Loop, MonotonicClock
    except Exception as e:                  # e.g. phrases.json missing or unparsable
        log.exception("import failed")
        fatal("bad_config", f"helper code or phrases.json cannot be loaded: {e}", 2)
    try:
        eng = engines.load(cfg, args.audio_dir, fault)
    except engines.EngineError as e:
        fatal(e.code, e.detail)
    except Exception as e:
        log.exception("load failed")
        fatal("load_failed", f"{type(e).__name__}: {e}")

    events = queue.Queue()
    frames = collections.deque(maxlen=200)
    eng.on_play_done = lambda token: events.put(("done", token))
    loop = Loop(eng, emit, cfg, MonotonicClock())
    load_s = round(time.monotonic() - T0, 1)

    with S.peek_lock:                       # no peek can be running when the reader starts
        S.reader_started = True
        threading.Thread(target=reader, args=(events, cfg["debug_transcripts"]), daemon=True).start()
    eng.source.start()
    threading.Thread(target=capture, args=(eng.source, frames, events), daemon=True).start()
    threading.Thread(target=ticker, args=(events,), daemon=True).start()
    threading.Thread(target=lock_watch, daemon=True).start()

    try:
        loop.start(load_s=load_s, rss_mb=round(psutil.Process().memory_info().rss / 1048576))
        while not loop.done:
            ev = events.get()
            kind = ev[0]
            if kind == "frame":
                if frames:
                    loop.on_frame(frames.popleft())
            elif kind == "op":
                loop.on_op(ev[1])
            elif kind == "done":
                loop.on_play_done(ev[1])
            elif kind == "tick":
                loop.tick()
    except Exception as e:
        log.exception("loop failed")
        fatal("helper_crashed", f"{type(e).__name__}: {e}")
    log.info("exit: %s", loop.exit_reason)
    shutdown(1 if loop.exit_reason == "no_mic" else 0)


def main():
    ap = argparse.ArgumentParser(prog="helper.main")
    ap.add_argument("--config", required=True)
    ap.add_argument("--lock-path")
    ap.add_argument("--log-dir")
    ap.add_argument("--audio-dir")
    ap.add_argument("--block-net", action="store_true")
    ap.add_argument("--audio-fault")
    ap.add_argument("--hf-home")
    run(ap.parse_args())


if __name__ == "__main__":
    main()
