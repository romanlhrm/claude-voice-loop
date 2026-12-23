"""Cooperative mic lock: a file holding the owning helper's process id (D9).

Creation is exclusive (O_CREAT|O_EXCL): of two helpers claiming at once exactly
one creates the file; the other gets FileExistsError and is told the winner's
id. An existing file is first moved aside (atomic rename), so it is never seen
half-written. Residual window: a claimer that moves aside a rival's brand-new
file puts it back if the content is not what it read, but a third party could
slip in during that put-back; the helper's 1 s re-read then sees the other id.

claim() results: None = go ahead; a pid = a live other owner; BUSY (-1) = a
truthy "someone holds it" value, never a pid (lock file unparseable, or still
locked by another process after the retries). A garbage lock file blocks
claims until it is deleted by hand, and the caller must report mic_busy naming
the lock file path. A live helper whose 1 s re-read briefly finds no file
treats it as "not moved".

On Windows rename/remove/create fail while another process has the file open;
each is retried (5 x 20 ms) on PermissionError, then claim returns BUSY,
release gives up silently and restore returns False. The moves aside use os.replace, so a stale aside
file left by an earlier helper with the same pid is overwritten. None
raises: any other OSError makes claim return BUSY, release give up and restore
return False.
"""
import os
import time

import psutil

BUSY = -1


def _read(path):
    """int id, None if the file is absent, or False if present but unparseable."""
    try:
        with open(path, encoding="ascii") as f:
            return int(f.read().strip())
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return False


def owner(path) -> int | None:
    """The id in the file, alive or not; None if absent or unreadable."""
    v = _read(path)
    return v if v is not False else None


def _retry(fn, *args):
    for i in range(5):
        try:
            return fn(*args)
        except PermissionError:
            if i == 4:
                raise
            time.sleep(0.02)


def _create(path, pid: int) -> None:
    """Exclusive create; FileExistsError if someone else holds the name."""
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        os.write(fd, str(pid).encode("ascii"))
    finally:
        os.close(fd)


def _remove_quietly(p):
    try:
        _retry(os.remove, p)
    except OSError:
        pass


def claim(path, pid: int) -> int | None:
    prev = _read(path)
    for _ in range(3):
        if prev is not False:
            break
        time.sleep(0.05)
        prev = _read(path)
    if prev is False:
        return BUSY
    if prev == pid:
        return None
    try:
        if prev is not None:
            aside = f"{path}.{pid}.old"
            try:
                _retry(os.replace, path, aside)   # replace: a stale aside of an earlier helper is overwritten
            except FileNotFoundError:
                pass  # a rival moved it first; the create below decides
            else:
                moved = _read(aside)
                if moved != prev:  # we moved a rival's fresh claim, not the one we read
                    try:
                        os.rename(aside, path)
                    except OSError:
                        _remove_quietly(aside)
                    return moved if isinstance(moved, int) else BUSY
                _remove_quietly(aside)
        try:
            _retry(_create, path, pid)
        except FileExistsError:
            now = _read(path)
            return now if isinstance(now, int) and now != pid else BUSY
    except OSError:     # PermissionError after the retries, or any other: fail closed
        return BUSY
    if prev is not None and psutil.pid_exists(prev):
        return prev
    return None


def release(path, pid: int) -> None:
    """Remove the file only if it names pid; never touches a foreign claim."""
    if _read(path) != pid:
        return
    grab = f"{path}.{pid}.rel"
    try:
        _retry(os.replace, path, grab)
    except OSError:
        return
    if _read(grab) == pid:
        _remove_quietly(grab)
        return
    try:
        os.rename(grab, path)  # not ours after all: put it back
    except OSError:
        _remove_quietly(grab)


def restore(path, owner: int) -> bool:
    """Put a live owner's id back (exclusive create, retried like the others); False if it could not, never raises."""
    try:
        _retry(_create, path, owner)
    except OSError:
        return False
    return True
