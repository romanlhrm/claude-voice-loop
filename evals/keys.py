"""Types keys into a live session's console with WriteConsoleInputW (ledger l.246: no focus change, no SendKeys, no
clipboard). Run as its OWN, detached process: it detaches from its console and attaches to the session's.

  python evals/keys.py <pid of the claude.exe session> esc|enter|up|down|text:<chars> ...

Refuses (exit 2) unless GetConsoleProcessList of the attached console lists the pid. Exit 0 when the records were
written, 1 on any API failure. Windows only. Never run this from an interactive shell you care about; live_common.
deny_by_keyboard starts it detached.
"""
import ctypes
import sys
import time
from ctypes import wintypes

VK = {'esc': 0x1B, 'enter': 0x0D, 'up': 0x26, 'down': 0x28}
KEY_EVENT = 0x0001
DELAY_S = 0.04


class KEY_EVENT_RECORD(ctypes.Structure):
    _fields_ = [('bKeyDown', wintypes.BOOL), ('wRepeatCount', wintypes.WORD), ('wVirtualKeyCode', wintypes.WORD),
                ('wVirtualScanCode', wintypes.WORD), ('uChar', wintypes.WCHAR), ('dwControlKeyState', wintypes.DWORD)]


class INPUT_RECORD(ctypes.Structure):
    class _E(ctypes.Union):
        _fields_ = [('KeyEvent', KEY_EVENT_RECORD)]
    _anonymous_ = ('Event',)
    _fields_ = [('EventType', wintypes.WORD), ('Event', _E)]


def records(token):
    """The key-down and key-up records of one token (a named key, or text:<chars>), as a list of (vk, char) pairs."""
    if token in VK:
        return [(VK[token], '\x1b' if token == 'esc' else '\r' if token == 'enter' else '\0')]
    if token.startswith('text:'):
        return [(0, c) for c in token[5:]]
    raise ValueError(f'unknown key {token!r}')


def make(vk, ch, down):
    r = INPUT_RECORD()
    r.EventType = KEY_EVENT
    k = r.KeyEvent
    k.bKeyDown, k.wRepeatCount, k.wVirtualKeyCode, k.wVirtualScanCode, k.uChar, k.dwControlKeyState = int(down), 1, vk, 0, ch, 0
    return r


def main(argv):
    pid, tokens = int(argv[1]), argv[2:]
    pairs = [p for t in tokens for p in records(t)]  # parse first: a bad token writes nothing
    k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    k32.FreeConsole()
    if not k32.AttachConsole(pid):
        print(f'keys: AttachConsole({pid}) failed: {ctypes.get_last_error()}')
        return 1
    try:
        procs = (wintypes.DWORD * 64)()
        n = k32.GetConsoleProcessList(procs, 64)
        if pid not in list(procs)[:n]:
            print(f'keys: refused, the attached console does not list pid {pid}: {list(procs)[:n]}')
            return 2
        k32.CreateFileW.restype = wintypes.HANDLE
        h = k32.CreateFileW('CONIN$', 0xC0000000, 3, None, 3, 0, None)  # GENERIC_READ|WRITE, SHARE_READ|WRITE, OPEN_EXISTING
        if h in (None, wintypes.HANDLE(-1).value):
            print('keys: cannot open CONIN$')
            return 1
        done = wintypes.DWORD()
        for vk, ch in pairs:
            for down in (True, False):
                rec = make(vk, ch, down)
                if not k32.WriteConsoleInputW(h, ctypes.byref(rec), 1, ctypes.byref(done)):
                    print(f'keys: WriteConsoleInputW failed: {ctypes.get_last_error()}')
                    return 1
            time.sleep(DELAY_S)
        print(f'keys: wrote {len(pairs)} key(s) to the console of pid {pid}')
        return 0
    finally:
        k32.FreeConsole()


if __name__ == '__main__':
    sys.exit(main(sys.argv))
