"""Stands in for the supervisor: starts a stuck worker in a job, then waits to be killed."""

import sys
import time

from deskpilot.supervisor.windows_job import Job

job = Job()
_, pid = job.start([sys.executable, "-c", "import ctypes;ctypes.PyDLL('kernel32').Sleep(-1)"])
print(pid, flush=True)
time.sleep(120)
