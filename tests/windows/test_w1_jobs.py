"""W-1: Job Objects end stuck workers, their children, and orphans. Windows only."""

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

if sys.platform != "win32":
    pytest.skip("NOT TESTED: needs Windows", allow_module_level=True)

import pywintypes
import win32api
import win32con
import win32event
import win32process

from deskpilot.supervisor.windows_job import Job, ended

RESULTS = Path(__file__).parents[2] / "evals" / "results"
# PyDLL keeps the interpreter lock, so no Python code in the worker can react.
STUCK = [sys.executable, "-c",
         "import ctypes,sys;open(sys.argv[1],'w').close();ctypes.PyDLL('kernel32').Sleep(-1)"]


def wait_for(path, seconds=15):
    limit = time.monotonic() + seconds
    while not path.exists() or (path.suffix == ".pid" and not path.read_text()):
        assert time.monotonic() < limit, "the worker did not start"
        time.sleep(0.01)


def alive(process) -> bool:
    return win32event.WaitForSingleObject(process, 0) == win32event.WAIT_TIMEOUT


def open_process(pid):
    return win32api.OpenProcess(win32con.SYNCHRONIZE | win32con.PROCESS_TERMINATE, False, pid)


def test_stuck_worker_is_ended_50_times(tmp_path):
    """Gate G-9 on Windows: 50 runs, each ended within 2 seconds."""
    times = []
    for i in range(50):
        job, ready = Job(), tmp_path / f"r{i}"
        process, _ = job.start([*STUCK, str(ready)])
        wait_for(ready)
        time.sleep(0.02)
        assert alive(process)
        t = time.perf_counter()
        job.end()
        assert ended(process, 2000)
        times.append((time.perf_counter() - t) * 1000)
        job.close()
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "windows_stop.json").write_text(json.dumps(
        {"n": len(times), "median_ms": sorted(times)[25], "max_ms": max(times)}))
    assert max(times) < 2000


def test_children_of_a_worker_are_ended_too(tmp_path):
    note = tmp_path / "child.pid"
    code = ("import subprocess,sys,time;p=subprocess.Popen([sys.executable,'-c',"
            "'import time;time.sleep(120)']);open(sys.argv[1],'w').write(str(p.pid));"
            "time.sleep(120)")
    job = Job()
    process, _ = job.start([sys.executable, "-c", code, str(note)])
    wait_for(note)
    child = open_process(int(note.read_text()))
    assert alive(process) and alive(child)
    job.end()
    assert ended(process, 2000) and ended(child, 2000)


def test_one_worker_can_be_ended_alone_and_the_outer_job_ends_the_rest(tmp_path):
    outer, a, b = Job(), Job(), Job()
    first, _ = a.start([*STUCK, str(tmp_path / "a")], parent=outer)
    second, _ = b.start([*STUCK, str(tmp_path / "b")], parent=outer)
    wait_for(tmp_path / "a")
    wait_for(tmp_path / "b")
    a.end()
    assert ended(first, 2000) and alive(second)
    outer.end()
    assert ended(second, 2000)


def test_a_worker_cannot_leave_its_job(tmp_path):
    note = tmp_path / "result"
    code = ("import subprocess,sys\n"
            "try:\n"
            "    subprocess.Popen([sys.executable,'-c','pass'],creationflags=0x01000000)\n"
            "    r='escaped'\n"
            "except OSError as e:\n"
            "    r=str(e.winerror)\n"
            "open(sys.argv[1],'w').write(r)")
    job = Job()
    process, _ = job.start([sys.executable, "-c", code, str(note)])
    assert ended(process, 20000)
    assert note.read_text() == "5"                # access denied


def test_workers_end_when_the_supervisor_is_killed():
    helper = subprocess.Popen([sys.executable, str(Path(__file__).with_name(
        "helper_supervisor.py"))], stdout=subprocess.PIPE, text=True)
    worker = open_process(int(helper.stdout.readline()))
    assert alive(worker)
    win32process.TerminateProcess(int(helper._handle), 9)
    assert ended(worker, 2000)
    helper.wait(5)


def test_a_process_that_cannot_join_the_job_never_runs(tmp_path):
    """It starts suspended, so a failure leaves nothing running outside the job."""
    note, job = tmp_path / "ran", Job()
    job.close()
    with pytest.raises((pywintypes.error, ValueError, TypeError)):
        job.start([sys.executable, "-c", "import sys;open(sys.argv[1],'w').close()", str(note)])
    time.sleep(1)
    assert not note.exists()
