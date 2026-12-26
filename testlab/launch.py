"""Start a core under a real supervisor, on Linux and on Windows.

`main(channel)` runs in the core process. Linux copies it by forking. Windows cannot fork, so the
function is saved to a file and a new process loads it. Only the test lab does this: the product
never loads code from a file.
"""

import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

if sys.platform == "win32":
    import cloudpickle
    from deskpilot.core.broker.pool import supervisor_channel
    from deskpilot.supervisor.windows_job import interpreter
else:
    from deskpilot.supervisor import process_control as pc
    from deskpilot.supervisor.supervisor import Supervisor

WINDOWS = sys.platform == "win32"
LOST = -99                       # the supervisor ended without a result


def start(data: Path, main: Callable, test_drivers: bool = False,
          panel: list[str] | None = None) -> tuple[int, Callable[[], int]]:
    """Returns the supervisor's process number, and a function that waits for the exit code."""
    if WINDOWS:
        fd, name = tempfile.mkstemp(suffix=".main", dir=data.parent)
        with os.fdopen(fd, "wb") as f:
            cloudpickle.dump(main, f)
        exe, extra = interpreter()
        child = subprocess.Popen([exe, "-X", "utf8", "-m", "deskpilot.supervisor.windows"],
                                 stdin=subprocess.PIPE, env={**os.environ, **extra})
        child.stdin.write((json.dumps({
            "data": str(data), "core_module": "testlab.launch", "core_config": {"main": name},
            "test_drivers": test_drivers, "panel": panel, "stderr": str(data / "stderr.log")}) + "\n").encode())
        child.stdin.close()

        def wait() -> int:
            code = child.wait()
            Path(name).unlink()
            return code
        return child.pid, wait

    r, w = os.pipe()

    def supervisor():
        os.close(r)
        code = Supervisor(data, main, test_drivers=test_drivers, panel=panel).run()
        os.write(w, str(code).encode())

    pid = pc.start(supervisor)
    os.close(w)

    def wait() -> int:
        with os.fdopen(r) as f:
            code = int(f.read() or LOST)
        os.waitpid(pid, 0)
        return code
    return pid, wait


def core_process() -> None:
    cfg = json.loads(sys.stdin.readline())
    with open(cfg["main"], "rb") as f:
        main = cloudpickle.load(f)
    main(supervisor_channel(cfg))


if __name__ == "__main__":
    core_process()
