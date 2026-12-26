"""Windows process control with Job Objects. Checked by tests/windows/test_w1_jobs.py."""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import ntsecuritycon as nt
import pywintypes
import win32api
import win32con
import win32event
import win32file
import win32job
import win32pipe
import win32process

# Nothing else from our environment reaches a child, so a key in it cannot leak that way.
KEEP_ENV = ("PATH", "PYTHONPATH", "SYSTEMROOT", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA",
            "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "SYSTEMDRIVE", "WINDIR",
            "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "PROGRAMDATA", "APPDATA")


def interpreter() -> tuple[str, dict[str, str]]:
    """The real Python and what it needs to find our packages.

    In a virtual environment python.exe only starts another process, so its process number would
    be the wrong one. Python's own multiprocessing does the same.

    pythonw.exe is only for the Start menu. A child gets python.exe with a hidden console, because
    without one every console program that the child starts would open a window.
    """
    def console(exe: str) -> str:
        p = Path(exe)
        return str(p.with_name("python.exe")) if p.name.lower() == "pythonw.exe" else exe
    mine = console(sys.executable)
    base = console(getattr(sys, "_base_executable", None) or mine)
    return base, {"__PYVENV_LAUNCHER__": mine} if base != mine else {}


def inheritable():
    sa = pywintypes.SECURITY_ATTRIBUTES()
    sa.bInheritHandle = True
    return sa


class Job:
    """Every process in the job ends when the last handle closes, even if we crash."""

    def __init__(self):
        self.handle = win32job.CreateJobObject(None, "")
        info = win32job.QueryInformationJobObject(
            self.handle, win32job.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"]["LimitFlags"] = win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(
            self.handle, win32job.JobObjectExtendedLimitInformation, info)

    def start(self, args: list[str], parent: "Job | None" = None,
              config: dict[str, Any] | None = None, stderr: Path | None = None):
        """Start suspended, join the outer job then this one, then run. No gap to escape in.

        `config` goes through standard input, so secrets are never on a command line.
        """
        read, write = win32pipe.CreatePipe(inheritable(), 65536)
        win32api.SetHandleInformation(write, win32con.HANDLE_FLAG_INHERIT, 0)
        out = win32file.CreateFile(
            str(stderr) if stderr else "NUL", nt.FILE_APPEND_DATA | win32con.SYNCHRONIZE,
            win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE, inheritable(),
            win32con.OPEN_ALWAYS, 0, None)
        si = win32process.STARTUPINFO()
        si.dwFlags = win32con.STARTF_USESTDHANDLES
        si.hStdInput, si.hStdOutput, si.hStdError = read, out, out
        env = {k: v for k, v in os.environ.items() if k.upper() in KEEP_ENV}
        env |= interpreter()[1]
        try:
            process, thread, pid, _ = win32process.CreateProcess(
                None, subprocess.list2cmdline(args), None, None, True,
                win32con.CREATE_SUSPENDED | win32con.CREATE_NO_WINDOW
                | win32con.CREATE_UNICODE_ENVIRONMENT, env, None, si)
        finally:
            read.Close()
            out.Close()
        try:
            for job in (parent, self):
                if job is not None:
                    win32job.AssignProcessToJobObject(job.handle, process)
        except Exception:
            win32process.TerminateProcess(process, 1)
            raise
        win32process.ResumeThread(thread)
        win32api.CloseHandle(thread)
        if config is not None:
            win32file.WriteFile(write, (json.dumps(config) + "\n").encode())
        write.Close()
        return process, pid

    def end(self) -> None:
        win32job.TerminateJobObject(self.handle, 1)

    def close(self) -> None:
        self.handle.Close()


def ended(process, timeout_ms: int) -> bool:
    return win32event.WaitForSingleObject(process, timeout_ms) == win32event.WAIT_OBJECT_0
