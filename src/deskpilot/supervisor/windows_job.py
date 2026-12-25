"""Windows process control with Job Objects. NOT TESTED: written on Linux, waiting for W-1."""

import subprocess

import win32api
import win32con
import win32event
import win32job
import win32process


class Job:
    """Every process in the job ends when the last handle closes, even if we crash."""

    def __init__(self):
        self.handle = win32job.CreateJobObject(None, "")
        info = win32job.QueryInformationJobObject(
            self.handle, win32job.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"]["LimitFlags"] = win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(
            self.handle, win32job.JobObjectExtendedLimitInformation, info)

    def start(self, args: list[str], parent: "Job | None" = None):
        """Start suspended, join the outer job then this one, then run. No gap to escape in."""
        process, thread, pid, _ = win32process.CreateProcess(
            None, subprocess.list2cmdline(args), None, None, False,
            win32con.CREATE_SUSPENDED | win32con.CREATE_NO_WINDOW, None, None,
            win32process.STARTUPINFO())
        try:
            for job in (parent, self):
                if job is not None:
                    win32job.AssignProcessToJobObject(job.handle, process)
        except Exception:
            win32process.TerminateProcess(process, 1)
            raise
        win32process.ResumeThread(thread)
        win32api.CloseHandle(thread)
        return process, pid

    def end(self) -> None:
        win32job.TerminateJobObject(self.handle, 1)

    def close(self) -> None:
        self.handle.Close()


def ended(process, timeout_ms: int) -> bool:
    return win32event.WaitForSingleObject(process, timeout_ms) == win32event.WAIT_OBJECT_0
