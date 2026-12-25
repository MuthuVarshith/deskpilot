"""Linux process control for development and tests. Windows uses windows_job.py."""

import ctypes
import os
import signal
import time
from collections.abc import Callable

PR_SET_PDEATHSIG = 1


def die_with_parent() -> None:
    ctypes.CDLL(None).prctl(PR_SET_PDEATHSIG, signal.SIGKILL)


def start(target: Callable[[], None]) -> int:
    """Fork a child that the kernel ends if this process dies."""
    parent = os.getpid()
    pid = os.fork()
    if pid:
        return pid
    code = 1
    try:
        signal.set_wakeup_fd(-1)
        for s in (signal.SIGUSR1, signal.SIGTERM, signal.SIGCHLD):
            signal.signal(s, signal.SIG_DFL)
        die_with_parent()
        if os.getppid() != parent:
            os._exit(1)
        target()
        code = 0
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
    except BaseException:
        import traceback
        traceback.print_exc()
    finally:
        os._exit(code)


def poll(pid: int) -> int | None:
    """Exit status, or None while it is running."""
    try:
        done, status = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        return -1
    return os.waitstatus_to_exitcode(status) if done else None


def end(pids: list[int], grace: float) -> dict[int, str]:
    """Ask politely, then end by force. Returns how each one stopped."""
    left, result = set(pids), {}
    for p in pids:
        _kill(p, signal.SIGTERM)
    limit = time.monotonic() + grace
    while left and time.monotonic() < limit:
        for p in list(left):
            if poll(p) is not None:
                left.discard(p)
                result[p] = "STOPPED"
        if left:
            time.sleep(0.002)
    for p in left:
        _kill(p, signal.SIGKILL)
    for p in left:
        try:
            os.waitpid(p, 0)
        except ChildProcessError:
            pass
        result[p] = "ENDED"
    return result


def _kill(pid: int, sig: int) -> None:
    try:
        os.kill(pid, sig)
    except ProcessLookupError:
        pass
